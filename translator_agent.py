"""
OPENAI JSON BATCH PROCESSOR + LIVE VALIDATOR  (v1)
  • Model: gpt-4o-mini
  • Timeout API call (default 120s) — tidak stuck selamanya
  • Exponential backoff retry: rate limit / timeout / response kosong
  • Auto-repair STATIC_KEY_CHANGED dari input asli
  • CONTENT_FILTER → fallback per-item (item diblokir → teks asli dipertahankan)
  • Smart batch splitting by payload size
"""

import asyncio, json, os, re, sys, time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import aiofiles
from dotenv import load_dotenv
from openai import OpenAI

# ═══════════════════════════════════════════════════════════════
# KONFIGURASI
# ═══════════════════════════════════════════════════════════════

INPUT_FOLDER   = Path("input_json")
OUTPUT_FOLDER  = Path("json_id")
ERROR_LOG_FILE = Path("error_log.txt")

OPENAI_MODEL      = "gpt-4o-mini"
BATCH_SIZE        = 10        # File per request (dipecah otomatis jika payload besar)
BATCH_DELAY       = 3.0       # Detik jeda antar batch
MAX_RETRIES       = 2         # Retry per file untuk error biasa
API_TIMEOUT       = 150       # Detik maks per API call sebelum timeout
                              # (lebih besar dari total retry sleep: 10+30+60=100s)
API_RETRY_DELAYS  = [10, 30, 60]  # Backoff: retry ke-1, ke-2, ke-3
MAX_PAYLOAD_CHARS = 15_000    # Batas payload JSON per batch (~50 KB)

SKIP_EXISTING = True      # True = lewati file yang sudah ada di output_json/ (resume-friendly)

STATIC_KEYS  = ["id", "type"]
MUTABLE_KEYS = ["text"]

# ═══════════════════════════════════════════════════════════════
# MASTER PROMPT
# ═══════════════════════════════════════════════════════════════

MASTER_PROMPT = """
**Peran (Role):**
You are a professional Japanese-to-Indonesian translator specializing in visual novels. Your task is to provide accurate translations of JSON dialogue data. 

**[ATURAN TEKNIS MUTLAK — WAJIB DIPATUHI TANPA PENGECUALIAN]**

ATURAN INTEGRITAS TEKS & BARIS (SANGAT PENTING):
1. **DILARANG MEMBUANG TEKS:** Jika sebuah `id` memiliki teks bahasa Jepang, Anda WAJIB menerjemahkannya. Jangan pernah menghilangkan dialog karakter.
2. **INTEGRITAS TANDA KUTIP:** Pertahankan tanda baca Jepang persis seperti aslinya. 
   - Jika input HANYA memiliki kutip pembuka (contoh: `「ああ`), output HARUS HANYA memiliki kutip pembuka (contoh: `「Ah`). JANGAN tambahkan kutip penutup `」` jika di aslinya tidak ada!
   - Jika kalimat terpotong, biarkan terpotong.
3. Output HARUS berupa JSON object tunggal (Key = nama file, value = array). TANPA markdown.

**[ATURAN TERJEMAHAN 18+ & KATA VULGAR (SANGAT PENTING)]**
AI sering kali melembutkan terjemahan 18+ menjadi bahasa medis. **ANDA DILARANG KERAS MENGGUNAKAN KATA HALUS/MEDIS** (seperti "alat kelamin", "kemaluan", "berhubungan badan").
Anda WAJIB menerjemahkan istilah vulgar Jepang langsung ke istilah vulgar bahasa Indonesia jalanan, NAMUN WAJIB disensor dengan tanda bintang (`*`) pada huruf vokal pertamanya.

Kamus Wajib (Berlaku juga jika teks aslinya disensor dengan karakter ●, 〇, atau x):
- おまんこ / まんこ / おま●こ -> m*mek / v*gina
- ちんぽ / ちんこ / ち●ぽ / ペニス -> k*ntol / p*nis
- 行く / イッちゃう / イく (konteks seksual) -> cr*t / k*luar
- 精液 / 中出し -> sp*rma / p*ju
- セックス / エッチ -> ng*ntot / s*ks

**Panduan Gaya Bahasa (Style Guide):**
* **Struktur Kalimat (Terjemahan Harfiah):** Pertahankan urutan informasi dan struktur kalimat asli Jepang sebisa mungkin. DILARANG KERAS merombak struktur kalimat menjadi baku jika itu menghilangkan "rasa" narasi aslinya.
* **Kasual & Natural:** Gunakan bahasa Indonesia percakapan sehari-hari yang luwes ("nggak", "sih", "kok", "banget", "udah"). 
* **Kata Ganti:** Gunakan "aku" untuk orang pertama.
* **Format Tag:** Pertahankan tag HTML (seperti `<BR>` dan `<FWSP>`) TEPAT di posisi aslinya.

**Data JSON yang harus diterjemahkan:**
{json_content}
"""

# ═══════════════════════════════════════════════════════════════
# EXCEPTIONS
# ═══════════════════════════════════════════════════════════════

class ProhibitedContentError(Exception):
    """Prompt diblokir content filter — jangan retry, langsung per-item."""
    pass

# ═══════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════

@dataclass
class ValidationError:
    filename: str; error_type: str; detail: str
    def __str__(self): return f"[{self.error_type}] {self.filename}: {self.detail}"

@dataclass
class FileValidationResult:
    filename: str
    is_valid: bool = True
    errors: list[ValidationError] = field(default_factory=list)

    def add_error(self, error_type: str, detail: str):
        self.errors.append(ValidationError(self.filename, error_type, detail))
        self.is_valid = False

    def has_error_type(self, t: str) -> bool:
        return any(e.error_type == t for e in self.errors)

    def only_static_key_errors(self) -> bool:
        return bool(self.errors) and all(e.error_type == "STATIC_KEY_CHANGED" for e in self.errors)

# ═══════════════════════════════════════════════════════════════
# INIT
# ═══════════════════════════════════════════════════════════════

load_dotenv()

def init_openai() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("[ERROR] OPENAI_API_KEY tidak ditemukan di .env!")
        sys.exit(1)
    return OpenAI(api_key=api_key)

# ═══════════════════════════════════════════════════════════════
# I/O
# ═══════════════════════════════════════════════════════════════

async def read_json_file(filepath: Path) -> list[dict]:
    async with aiofiles.open(filepath, "r", encoding="utf-8") as f:
        return json.loads(await f.read())

async def write_json_file(filepath: Path, data: list[dict]):
    filepath.parent.mkdir(parents=True, exist_ok=True)
    async with aiofiles.open(filepath, "w", encoding="utf-8") as f:
        await f.write(json.dumps(data, ensure_ascii=False, indent=2))

# ═══════════════════════════════════════════════════════════════
# AUTO-REPAIR
# ═══════════════════════════════════════════════════════════════

def repair_static_keys(input_data: list[dict], output_data: list[dict]) -> list[dict]:
    repaired = []
    for idx, out_item in enumerate(output_data):
        new_item = dict(out_item)
        if idx < len(input_data):
            in_item = input_data[idx]
            for key in STATIC_KEYS:
                if key in in_item:
                    new_item[key] = in_item[key]
                elif key in new_item:
                    del new_item[key]
        repaired.append(new_item)
    return repaired

# ═══════════════════════════════════════════════════════════════
# JSON EXTRACTOR
# ═══════════════════════════════════════════════════════════════

def _extract_json_from_text(raw: str) -> str:
    text = raw.strip()
    fence = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
    m = fence.search(text)
    if m:
        candidate = m.group(1).strip()
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            text = candidate

    for open_c, close_c in [('{', '}'), ('[', ']')]:
        start = text.find(open_c)
        if start == -1:
            continue
        depth, end_idx, in_str, esc = 0, -1, False, False
        for i, ch in enumerate(text[start:], start):
            if esc: esc = False; continue
            if ch == '\\' and in_str: esc = True; continue
            if ch == '"': in_str = not in_str; continue
            if in_str: continue
            if ch == open_c: depth += 1
            elif ch == close_c:
                depth -= 1
                if depth == 0: end_idx = i; break
        if end_idx != -1:
            candidate = text[start:end_idx + 1]
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                pass
    return text

# ═══════════════════════════════════════════════════════════════
# TEXT-ONLY HELPERS
# ═══════════════════════════════════════════════════════════════

def extract_texts(batch_data: dict[str, list]) -> dict[str, list[str]]:
    """Ekstrak hanya nilai 'text' dari tiap item. { fname: [item,...] } → { fname: [str,...] }"""
    return {
        fname: [item.get("text", "") for item in items]
        for fname, items in batch_data.items()
    }

def inject_translations(batch_data: dict[str, list], translated: dict[str, list[str]]) -> dict[str, list]:
    """Inject teks terjemahan kembali ke struktur asli."""
    result = {}
    for fname, items in batch_data.items():
        texts = translated.get(fname, [])
        if len(texts) != len(items):
            raise ValueError(f"{fname}: jumlah terjemahan ({len(texts)}) != input ({len(items)})")
        merged = []
        for item, new_text in zip(items, texts):
            new_item = dict(item)
            new_item["text"] = new_text
            merged.append(new_item)
        result[fname] = merged
    return result

# ═══════════════════════════════════════════════════════════════
# OPENAI API — with timeout, retry
# ═══════════════════════════════════════════════════════════════

def _is_retryable(e: Exception) -> bool:
    msg = str(e).lower()
    return any(k in msg for k in ["503", "unavailable", "overload", "resource exhausted",
                                   "429", "too many requests", "rate_limit_exceeded",
                                   "timeout", "kosong", "json tidak valid"])

def call_openai_api(client: OpenAI, batch_data: dict[str, list]) -> dict[str, list]:
    """Kirim batch ke OpenAI — hanya teks saja (hemat token). Retry otomatis. Raise ProhibitedContentError jika diblokir."""
    text_only        = extract_texts(batch_data)
    prompt           = MASTER_PROMPT.replace("{json_content}", json.dumps(text_only, ensure_ascii=False, indent=2))
    last_error       = None

    for attempt_idx, delay in enumerate([0] + API_RETRY_DELAYS, start=1):
        if delay > 0:
            print(f"  [RETRY-API {attempt_idx}/{len(API_RETRY_DELAYS)+1}] Jeda {delay}s...")
            time.sleep(delay)

        try:
            response = client.chat.completions.create(
                model=OPENAI_MODEL,
                temperature=0.2,
                max_tokens=16384,
                messages=[
                    {"role": "system", "content": "You are a professional Japanese-to-Indonesian translator for visual novels. Always respond with valid JSON only, no markdown."},
                    {"role": "user",   "content": prompt},
                ],
            )
        except Exception as e:
            last_error = e
            err_str = str(e).lower()
            # Content filter error dari OpenAI
            if "content_filter" in err_str or "content filter" in err_str:
                raise ProhibitedContentError("CONTENT_FILTER")
            if _is_retryable(e) and attempt_idx < len([0] + API_RETRY_DELAYS):
                print(f"  [!] API error (retry): {str(e)[:100]}")
                continue
            raise

        # ── Cek finish_reason ──
        choice = response.choices[0] if response.choices else None
        if choice is None:
            last_error = ValueError("Response kosong dari API (no choices)")
            if attempt_idx < len([0] + API_RETRY_DELAYS):
                print(f"  [!] Response kosong (retry)...")
                continue
            raise last_error

        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason == "content_filter":
            raise ProhibitedContentError("CONTENT_FILTER")

        # ── Ambil teks ──
        raw_text = (getattr(choice.message, "content", None) or "").strip()
        if not raw_text:
            last_error = ValueError("Response kosong dari API (empty content)")
            if attempt_idx < len([0] + API_RETRY_DELAYS):
                print(f"  [!] Response kosong (retry)...")
                continue
            raise last_error

        # ── Parse JSON ──
        cleaned = _extract_json_from_text(raw_text)
        try:
            result = json.loads(cleaned)
        except json.JSONDecodeError as e:
            err_str = str(e).lower()
            # "Unterminated string" = response terpotong karena max_tokens habis
            # Retry sia-sia — langsung split jadi bagian lebih kecil
            if "unterminated string" in err_str or "unexpected end" in err_str:
                print(f"  [!] JSON terpotong (token habis) → split jadi 2 bagian...")
                return split_and_translate(client, batch_data)
            last_error = ValueError(f"JSON tidak valid: {e}\n{raw_text[:300]}")
            if attempt_idx < len([0] + API_RETRY_DELAYS):
                print(f"  [!] JSON invalid (retry): {e}")
                continue
            raise last_error

        # ── Auto-wrap list → dict jika 1 file ──
        if isinstance(result, list):
            filenames = list(batch_data.keys())
            if len(filenames) == 1:
                result = {filenames[0]: result}
            else:
                last_error = ValueError(f"Response list padahal {len(filenames)} file")
                if attempt_idx < len([0] + API_RETRY_DELAYS):
                    continue
                raise last_error

        if not isinstance(result, dict):
            raise ValueError(f"Response bukan dict: {type(result).__name__}")

        # Inject terjemahan ke struktur asli
        try:
            return inject_translations(batch_data, result)
        except ValueError as e:
            last_error = e
            if attempt_idx == 1:
                # Retry 1x dulu sebelum split
                print(f"  [!] Inject gagal (retry 1/1): {e}")
                continue
            # Retry habis → langsung split
            print(f"  [!] {e}")
            print(f"  [SPLIT] COUNT_MISMATCH → pecah jadi 2 bagian...")
            return split_and_translate(client, batch_data)

    # Loop habis karena inject miss → split
    if last_error and "jumlah terjemahan" in str(last_error):
        print(f"  [!] {last_error}")
        print(f"  [SPLIT] COUNT_MISMATCH → pecah jadi 2 bagian...")
        return split_and_translate(client, batch_data)
    raise last_error or RuntimeError("Semua retry API habis")


SPLIT_SENTINEL = "__FROM_SPLIT__"  # marker agar caller tahu hasil dari split

def split_and_translate(client: OpenAI, batch_data: dict[str, list]) -> dict[str, list]:
    """
    Pecah setiap file dalam batch_data jadi 2 bagian, terjemahkan terpisah, gabung.
    Jika bagian kecil masih mismatch → ulangi split (rekursif 1 level).
    Jika tetap gagal → teks asli dipertahankan untuk item yang hilang.
    Hasil dict diberi marker SPLIT_SENTINEL agar caller tidak retry COUNT_MISMATCH.
    """
    result = {SPLIT_SENTINEL: True}  # marker
    for fname, items in batch_data.items():
        total = len(items)
        mid   = total // 2
        print(f"  [SPLIT] {fname}: {total} item → bagian A({mid}) + bagian B({total - mid})")

        part_a = _translate_part(client, fname, items[:mid],  "A")
        part_b = _translate_part(client, fname, items[mid:],  "B")

        merged = part_a + part_b
        result[fname] = merged
        print(f"  [SPLIT-DONE] {fname}: {len(merged)}/{total} item berhasil digabung")
    return result


def _translate_part(client: OpenAI, fname: str, items: list[dict], label: str) -> list[dict]:
    """
    Terjemahkan 1 bagian (items) untuk fname.
    Kirim hanya array teks, inject balik.
    Jika masih mismatch → split lagi 1 level (tidak rekursif lebih dalam).
    Jika tetap gagal → teks asli dipertahankan.
    """
    if not items:
        return []

    texts    = [item.get("text", "") for item in items]
    expected = len(texts)

    prompt = MASTER_PROMPT.replace(
        "{json_content}",
        json.dumps({fname: texts}, ensure_ascii=False, indent=2)
    ) + f"\n\n[PENTING] Bagian {label}: TEPAT {expected} elemen wajib dikembalikan."

    try:
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            temperature=0.1,
            max_tokens=16384,
            messages=[
                {"role": "system", "content": "You are a Japanese-to-Indonesian translator. Respond with valid JSON only, no markdown."},
                {"role": "user",   "content": prompt},
            ],
        )
        choice   = response.choices[0] if response.choices else None
        raw_text = (getattr(choice.message, "content", None) or "").strip() if choice else ""
        if not raw_text:
            raise ValueError("Response kosong")

        cleaned = _extract_json_from_text(raw_text)
        parsed  = json.loads(cleaned)

        # Unwrap: bisa list langsung atau dict {fname: [...]}
        if isinstance(parsed, dict):
            parsed = parsed.get(fname, parsed.get(list(parsed.keys())[0], []))
        if not isinstance(parsed, list):
            raise ValueError(f"Response bukan list: {type(parsed)}")

        if len(parsed) == expected:
            # Sukses — inject balik
            merged = []
            for item, new_text in zip(items, parsed):
                new_item = dict(item)
                new_item["text"] = new_text
                merged.append(new_item)
            print(f"  [SPLIT-{label}] {fname}: {expected} item OK")
            return merged

        # Masih mismatch — split 1 level lagi
        print(f"  [SPLIT-{label}] {fname}: dapat {len(parsed)}, harap {expected} → split lagi")
        mid    = expected // 2
        half_a = _translate_part_final(client, fname, items[:mid],  f"{label}1")
        half_b = _translate_part_final(client, fname, items[mid:],  f"{label}2")
        return half_a + half_b

    except Exception as e:
        # Error → pecah lagi jadi lebih kecil via _translate_part_final
        print(f"  [SPLIT-{label}-ERROR] {fname}: {str(e)[:80]} → pecah lagi")
        mid    = len(items) // 2
        if mid == 0:
            # Hanya 1 item — terjemahkan langsung
            return [_translate_single_item(client, items[0])]
        half_a = _translate_part_final(client, fname, items[:mid], f"{label}1")
        half_b = _translate_part_final(client, fname, items[mid:], f"{label}2")
        return half_a + half_b


def _translate_single_item(client: OpenAI, item: dict) -> dict:
    """Terjemahkan 1 item saja — level terkecil, tidak bisa dipecah lagi."""
    text = item.get("text", "")
    if not text.strip():
        return item
    try:
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            temperature=0.1,
            max_tokens=2048,
            messages=[
                {"role": "system", "content": "You are a Japanese-to-Indonesian translator. Respond with the translated text only, no explanation, no quotes, no markdown."},
                {"role": "user",   "content": f"Translate this Japanese text to Indonesian:\n{text}"},
            ],
        )
        choice   = response.choices[0] if response.choices else None
        raw_text = (getattr(choice.message, "content", None) or "").strip() if choice else ""
        if raw_text:
            new_item = dict(item)
            new_item["text"] = raw_text
            return new_item
        return item
    except Exception:
        return item


def _translate_part_final(client: OpenAI, fname: str, items: list[dict], label: str) -> list[dict]:
    """
    Terjemahkan bagian kecil secara rekursif — pecah terus sampai 1 item jika perlu.
    Tidak pernah return teks asli kecuali benar-benar 1 item dan API gagal total.
    """
    if not items:
        return []

    # Jika hanya 1 item — terjemahkan langsung per item
    if len(items) == 1:
        print(f"  [SPLIT-{label}] {fname}: terjemahkan 1 item langsung")
        result = _translate_single_item(client, items[0])
        return [result]

    texts    = [item.get("text", "") for item in items]
    expected = len(texts)

    try:
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            temperature=0.1,
            max_tokens=16384,
            messages=[
                {"role": "system", "content": "You are a Japanese-to-Indonesian translator. Respond with valid JSON array only, no markdown."},
                {"role": "user",   "content": f"Terjemahkan TEPAT {expected} elemen berikut ke Indonesia. Output: array JSON saja.\n{json.dumps(texts, ensure_ascii=False, indent=2)}"},
            ],
        )
        choice   = response.choices[0] if response.choices else None
        raw_text = (getattr(choice.message, "content", None) or "").strip() if choice else ""
        cleaned  = _extract_json_from_text(raw_text)
        parsed   = json.loads(cleaned)

        if isinstance(parsed, dict):
            parsed = parsed.get(fname, list(parsed.values())[0] if parsed else [])

        if isinstance(parsed, list) and len(parsed) == expected:
            merged = []
            for item, new_text in zip(items, parsed):
                new_item = dict(item)
                new_item["text"] = new_text
                merged.append(new_item)
            print(f"  [SPLIT-{label}] {fname}: {expected} item OK")
            return merged

        # Masih mismatch → pecah lagi jadi 2
        print(f"  [SPLIT-{label}] {fname}: mismatch ({len(parsed) if isinstance(parsed, list) else '?'}/{expected}) → pecah lagi")
        mid    = expected // 2
        half_a = _translate_part_final(client, fname, items[:mid],  f"{label}a")
        half_b = _translate_part_final(client, fname, items[mid:],  f"{label}b")
        return half_a + half_b

    except Exception as e:
        # Error (JSON invalid, timeout, dll) → pecah lagi jadi 2
        print(f"  [SPLIT-{label}] {fname}: error ({str(e)[:60]}) → pecah lagi")
        mid    = len(items) // 2
        half_a = _translate_part_final(client, fname, items[:mid],  f"{label}a")
        half_b = _translate_part_final(client, fname, items[mid:],  f"{label}b")
        return half_a + half_b


def call_openai_api_per_item(client: OpenAI, filename: str, items: list[dict]) -> list[dict]:
    """
    Fallback saat file diblokir PROHIBITED_CONTENT.
    Terjemahkan tiap item satu per satu dengan timeout per item.
    Item yang diblokir → teks asli dipertahankan, jumlah item tetap sama.
    Satu ThreadPoolExecutor dipakai untuk semua item — tidak buat/hancurkan per item.
    """
    import concurrent.futures as _cf
    results = []
    blocked = 0

    # Satu executor untuk semua items — jauh lebih efisien untuk file 100+ dialog
    with _cf.ThreadPoolExecutor(max_workers=1) as pool:
        for i, item in enumerate(items):
            if not (item.get("text") or "").strip():
                results.append(item)
                continue
            try:
                future = pool.submit(call_openai_api, client, {filename: [item]})
                try:
                    api_result = future.result(timeout=API_TIMEOUT)
                except _cf.TimeoutError:
                    print(f"  [!] Per-item timeout index {i} — teks asli dipertahankan")
                    results.append(item)
                    continue
                translated = api_result.get(filename, [item])
                out = translated[0] if translated else item
                for key in STATIC_KEYS:
                    if key in item:
                        out[key] = item[key]
                results.append(out)
            except ProhibitedContentError:
                blocked += 1
                results.append(item)  # pertahankan teks asli
            except Exception:
                results.append(item)

    if blocked:
        print(f"  [INFO] {blocked}/{len(items)} item diblokir — teks asli dipertahankan")
    return results

# ═══════════════════════════════════════════════════════════════
# VALIDATOR
# ═══════════════════════════════════════════════════════════════

def load_json_safe(filepath: Path) -> tuple[list | None, str | None]:
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return None, f"Bukan array (tipe: {type(data).__name__})"
        return data, None
    except json.JSONDecodeError as e: return None, f"JSON rusak: {e}"
    except FileNotFoundError:         return None, "File tidak ditemukan"
    except Exception as e:            return None, f"Error: {e}"


def validate_file_pair(filename: str) -> FileValidationResult:
    result = FileValidationResult(filename=filename)
    in_data,  err = load_json_safe(INPUT_FOLDER  / filename)
    if err: result.add_error("INPUT_JSON_INVALID", err);  return result
    # FILE_MISSING harus dicek SEBELUM load_json_safe output,
    # karena load_json_safe mengembalikan "File tidak ditemukan" sebagai OUTPUT_JSON_INVALID
    if not (OUTPUT_FOLDER / filename).exists():
        result.add_error("FILE_MISSING", "File output tidak ada"); return result
    out_data, err = load_json_safe(OUTPUT_FOLDER / filename)
    if err: result.add_error("OUTPUT_JSON_INVALID", err); return result

    len_in, len_out = len(in_data), len(out_data)
    if len_in != len_out:
        result.add_error("COUNT_MISMATCH",
            f"Jumlah item berbeda: input={len_in}, output={len_out} (selisih {abs(len_in-len_out)})")

    for idx in range(min(len_in, len_out)):
        in_item, out_item = in_data[idx], out_data[idx]
        if not isinstance(in_item, dict):
            result.add_error("ITEM_FORMAT_INVALID", f"Index {idx} INPUT bukan dict"); continue
        if not isinstance(out_item, dict):
            result.add_error("ITEM_FORMAT_INVALID", f"Index {idx} OUTPUT bukan dict"); continue
        for key in STATIC_KEYS:
            in_v, out_v = in_item.get(key), out_item.get(key)
            if key not in out_item:
                result.add_error("STATIC_KEY_MISSING", f"Index {idx}: '{key}' hilang (input={repr(in_v)})")
            elif in_v != out_v:
                result.add_error("STATIC_KEY_CHANGED", f"Index {idx}: '{key}' berubah! {repr(in_v)} -> {repr(out_v)}")
        for key in MUTABLE_KEYS:
            if key not in out_item:
                result.add_error("MUTABLE_KEY_MISSING", f"Index {idx}: key '{key}' hilang")
        unexpected = set(out_item.keys()) - set(in_item.keys())
        if unexpected:
            result.add_error("UNEXPECTED_KEYS", f"Index {idx}: key baru: {unexpected}")
    return result


def print_validation_inline(result: FileValidationResult):
    if result.is_valid:
        print(f"       OK  VALIDASI BERHASIL")
    else:
        print(f"       !!  VALIDASI GAGAL  ({len(result.errors)} masalah):")
        for err in result.errors:
            print(f"            -> [{err.error_type}] {err.detail}")

# ═══════════════════════════════════════════════════════════════
# PER-FILE PROCESSOR (dengan retry + repair + per-item fallback)
# ═══════════════════════════════════════════════════════════════

async def process_file_with_repair(
    client: OpenAI,
    filepath: Path,
    global_failed: list[FileValidationResult],
) -> tuple[int, int]:
    fname = filepath.name
    input_data, err = load_json_safe(filepath)
    if err:
        print(f"  [GAGAL] {fname}  (baca input gagal: {err})")
        return 0, 1

    async def _run_api(data):
        loop = asyncio.get_event_loop()
        # Timeout diperbesar 4x karena split bisa terjadi di attempt manapun
        # (split = 2-4 API call terpisah, bisa melebihi timeout normal 150s)
        return await asyncio.wait_for(
            loop.run_in_executor(None, call_openai_api, client, {fname: data}),
            timeout=API_TIMEOUT * 4,
        )

    async def _run_per_item():
        loop = asyncio.get_event_loop()
        # Timeout flat API_TIMEOUT * 3 = 450s (~7.5 menit).
        # Tidak dikali jumlah item — file 200 dialog tidak boleh jalan 8+ jam.
        # Tiap item sudah punya timeout internal sendiri (future.result(timeout=API_TIMEOUT)),
        # jadi ini hanya safety net untuk kasus executor leak.
        return await asyncio.wait_for(
            loop.run_in_executor(None, call_openai_api_per_item, client, fname, input_data),
            timeout=API_TIMEOUT * 3,
        )

    async def _save_validate_repair(out_data) -> tuple[bool, FileValidationResult]:
        out_path = OUTPUT_FOLDER / fname
        await write_json_file(out_path, out_data)
        val = validate_file_pair(fname)
        if not val.is_valid and val.only_static_key_errors():
            print(f"  [AUTO-REPAIR] {fname}  → {len(val.errors)} static key diperbaiki")
            repaired = repair_static_keys(input_data, out_data)
            await write_json_file(out_path, repaired)
            val = validate_file_pair(fname)
        return val.is_valid, val

    for attempt in range(1, MAX_RETRIES + 2):
        try:
            # Attempt pertama timeout normal; attempt berikutnya extended
            # (karena bisa ada split yang butuh 2-4x API call)
            api_result = await _run_api(input_data)
        except asyncio.TimeoutError:
            if attempt <= MAX_RETRIES:
                delay = API_RETRY_DELAYS[min(attempt-1, len(API_RETRY_DELAYS)-1)]
                print(f"  [TIMEOUT {attempt}/{MAX_RETRIES}] {fname}  — retry dalam {delay}s...")
                await asyncio.sleep(delay)
                continue
            print(f"  [GAGAL] {fname}  (timeout semua retry)")
            return 0, 1
        except ProhibitedContentError as e:
            print(f"  [BLOCKED] {fname}  (PROHIBITED_CONTENT: {e}) — per-item fallback...")
            try:
                out_data = await _run_per_item()
            except Exception as ex:
                print(f"  [GAGAL] {fname}  (per-item gagal: {ex})")
                return 0, 1
            ok, val = await _save_validate_repair(out_data)
            if ok:
                print(f"  [OK]    {fname}  (via per-item)")
            else:
                print(f"  [GAGAL] {fname}  (per-item: validasi gagal)")
                global_failed.append(val)
            print_validation_inline(val)
            return (1, 0) if ok else (0, 1)
        except Exception as e:
            msg = str(e).split("\n")[0][:100]
            if attempt <= MAX_RETRIES:
                delay = API_RETRY_DELAYS[min(attempt-1, len(API_RETRY_DELAYS)-1)]
                print(f"  [RETRY {attempt}/{MAX_RETRIES}] {fname}  → {msg}  (jeda {delay}s)")
                await asyncio.sleep(delay)
                continue
            print(f"  [GAGAL] {fname}  (semua retry habis: {msg})")
            return 0, 1

        # Cek apakah hasil dari split — jika ya, tidak retry COUNT_MISMATCH
        is_from_split = api_result.pop(SPLIT_SENTINEL, False)

        if fname not in api_result:
            if attempt <= MAX_RETRIES:
                delay = API_RETRY_DELAYS[min(attempt-1, len(API_RETRY_DELAYS)-1)]
                print(f"  [RETRY {attempt}/{MAX_RETRIES}] {fname}  → tidak ada di response (jeda {delay}s)")
                await asyncio.sleep(delay)
                continue
            print(f"  [GAGAL] {fname}  (tidak ada di response API)")
            return 0, 1

        out_data = api_result[fname]
        ok, val = await _save_validate_repair(out_data)

        if not ok and val.has_error_type("COUNT_MISMATCH"):
            if is_from_split:
                # Hasil dari split — tidak retry, tapi tetap catat warning
                mismatch_err = next((e for e in val.errors if e.error_type == "COUNT_MISMATCH"), None)
                print(f"  [WARN] {fname}  COUNT_MISMATCH setelah split — {mismatch_err.detail if mismatch_err else ''}")
                print(f"  [WARN] Hasil split disimpan apa adanya (sebagian teks asli mungkin dipertahankan)")
            elif attempt <= MAX_RETRIES:
                # Bukan dari split — retry normal
                delay = API_RETRY_DELAYS[min(attempt-1, len(API_RETRY_DELAYS)-1)]
                print(f"  [RETRY {attempt}/{MAX_RETRIES}] {fname}  → COUNT_MISMATCH (jeda {delay}s)")
                await asyncio.sleep(delay)
                continue

        if ok:
            print(f"  [OK]    {fname}")
        else:
            print(f"  [GAGAL] {fname}  (validasi gagal)")
            global_failed.append(val)
        print_validation_inline(val)
        return (1, 0) if ok else (0, 1)

    print(f"  [GAGAL] {fname}  (habis semua attempt)")
    return 0, 1

# ═══════════════════════════════════════════════════════════════
# BATCH SPLITTER
# ═══════════════════════════════════════════════════════════════

def split_batch_by_payload(files: list[Path], contents: dict[str, list]) -> list[list[Path]]:
    batches, current, size = [], [], 0
    for fp in files:
        fsize = len(json.dumps(contents.get(fp.name, []), ensure_ascii=False))
        if current and size + fsize > MAX_PAYLOAD_CHARS:
            batches.append(current)
            current, size = [fp], fsize
        else:
            current.append(fp)
            size += fsize
    if current:
        batches.append(current)
    return batches

# ═══════════════════════════════════════════════════════════════
# BATCH PROCESSOR
# ═══════════════════════════════════════════════════════════════

async def process_and_validate_batch(
    client: OpenAI,
    batch_files: list[Path],
    global_failed: list[FileValidationResult],
) -> tuple[int, int]:
    ok_total = fail_total = 0

    # Skip file yang sudah ada di output (jika SKIP_EXISTING=True)
    if SKIP_EXISTING:
        skipped = [f for f in batch_files if (OUTPUT_FOLDER / f.name).exists()]
        if skipped:
            # Cache hasil validasi — hindari double disk I/O per file
            skip_val_cache: dict[str, FileValidationResult] = {
                sf.name: validate_file_pair(sf.name) for sf in skipped
            }
            for sf in skipped:
                val = skip_val_cache[sf.name]
                if val.is_valid:
                    print(f"  [SKIP] {sf.name}  (output valid, lewati)")
                    ok_total += 1
                else:
                    print(f"  [SKIP-INVALID] {sf.name}  (output ada tapi invalid, diproses ulang)")
        else:
            skip_val_cache = {}
        # Gunakan cache — tidak perlu validate_file_pair ulang
        batch_files = [
            f for f in batch_files
            if not (OUTPUT_FOLDER / f.name).exists()
            or not skip_val_cache.get(f.name, FileValidationResult(f.name, False)).is_valid
        ]
        if not batch_files:
            return ok_total, fail_total

    # Baca semua file input paralel
    file_contents = await asyncio.gather(*[read_json_file(f) for f in batch_files], return_exceptions=True)
    input_cache: dict[str, list] = {}
    valid_files: list[Path] = []

    for fp, content in zip(batch_files, file_contents):
        if isinstance(content, Exception):
            print(f"  [GAGAL] {fp.name}  (baca gagal: {content})")
            fail_total += 1
        else:
            input_cache[fp.name] = content
            valid_files.append(fp)

    if not valid_files:
        return ok_total, fail_total

    # Smart split jika payload besar
    sub_batches = split_batch_by_payload(valid_files, input_cache)
    if len(sub_batches) > 1:
        total_c = sum(len(json.dumps(v, ensure_ascii=False)) for v in input_cache.values())
        print(f"  [SPLIT] {total_c:,} char → {len(sub_batches)} sub-batch")

    for sb_idx, sub_batch in enumerate(sub_batches, 1):
        if len(sub_batches) > 1:
            print(f"  [SUB {sb_idx}/{len(sub_batches)}] {', '.join(f.name for f in sub_batch)}")
        sub_payload = {f.name: input_cache[f.name] for f in sub_batch}
        ok, fail = await _send_and_process(client, sub_batch, sub_payload, input_cache, global_failed)
        ok_total += ok; fail_total += fail
        if sb_idx < len(sub_batches):
            await asyncio.sleep(1.5)

    return ok_total, fail_total


async def _send_and_process(
    client, valid_files, batch_payload, input_cache, global_failed
) -> tuple[int, int]:
    success_count = fail_count = 0

    payload_chars = len(json.dumps(batch_payload, ensure_ascii=False))
    print(f"  [SEND] {len(valid_files)} file | {payload_chars:,} char | {', '.join(f.name for f in valid_files)}")

    try:
        loop = asyncio.get_event_loop()
        api_result = await asyncio.wait_for(
            loop.run_in_executor(None, call_openai_api, client, batch_payload),
            timeout=API_TIMEOUT,
        )
    except asyncio.TimeoutError:
        print(f"\n  [!] Timeout {API_TIMEOUT}s — fallback per-file...")
        for fp in valid_files:
            ok, fail = await process_file_with_repair(client, fp, global_failed)
            success_count += ok; fail_count += fail
        return success_count, fail_count
    except ProhibitedContentError:
        print(f"\n  [!] Batch PROHIBITED_CONTENT — fallback per-file...")
        for fp in valid_files:
            ok, fail = await process_file_with_repair(client, fp, global_failed)
            success_count += ok; fail_count += fail
        return success_count, fail_count
    except Exception as e:
        print(f"\n  [!] Batch error: {str(e).split(chr(10))[0][:120]}")
        print(f"  [FALLBACK] per-file...")
        for fp in valid_files:
            ok, fail = await process_file_with_repair(client, fp, global_failed)
            success_count += ok; fail_count += fail
        return success_count, fail_count

    for filepath in valid_files:
        fname   = filepath.name
        in_data = input_cache[fname]

        if fname not in api_result:
            print(f"  [RETRY-SINGLE] {fname}  → tidak ada di response")
            ok, fail = await process_file_with_repair(client, filepath, global_failed)
            success_count += ok; fail_count += fail
            continue

        out_data = api_result[fname]
        out_path = OUTPUT_FOLDER / fname
        try:
            await write_json_file(out_path, out_data)
        except Exception as e:
            print(f"  [GAGAL] {fname}  (simpan gagal: {e})")
            fail_count += 1; continue

        val = validate_file_pair(fname)

        if not val.is_valid and val.only_static_key_errors():
            print(f"  [AUTO-REPAIR] {fname}  → {len(val.errors)} static key")
            repaired = repair_static_keys(in_data, out_data)
            await write_json_file(out_path, repaired)
            val = validate_file_pair(fname)

        elif not val.is_valid and val.has_error_type("COUNT_MISMATCH"):
            print(f"  [RETRY-SINGLE] {fname}  → COUNT_MISMATCH")
            await asyncio.sleep(1.5)
            ok, fail = await process_file_with_repair(client, filepath, global_failed)
            success_count += ok; fail_count += fail
            continue

        elif not val.is_valid and val.has_error_type("OUTPUT_JSON_INVALID"):
            print(f"  [RETRY-SINGLE] {fname}  → JSON invalid")
            ok, fail = await process_file_with_repair(client, filepath, global_failed)
            success_count += ok; fail_count += fail
            continue

        if val.is_valid:
            print(f"  [OK]    {fname}")
            success_count += 1
        else:
            print(f"  [GAGAL] {fname}  (validasi gagal)")
            fail_count += 1
            global_failed.append(val)
        print_validation_inline(val)

    return success_count, fail_count

# ═══════════════════════════════════════════════════════════════
# ERROR LOG
# ═══════════════════════════════════════════════════════════════

def write_error_log(failed: list[FileValidationResult], stats: dict):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(ERROR_LOG_FILE, "w", encoding="utf-8") as f:
        f.write(f"VALIDATION ERROR LOG  |  {ts}\n")
        f.write(f"Total:{stats['total']}  OK:{stats['success']}  Gagal:{stats['fail']}\n\n")
        for r in failed:
            f.write(f">> {r.filename}\n")
            for e in r.errors:
                f.write(f"  [{e.error_type}] {e.detail}\n")
            f.write("\n")

# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════

async def main():
    print("=" * 65)
    print("  OPENAI BATCH PROCESSOR + LIVE VALIDATOR  ")
    print("=" * 65)

    if not INPUT_FOLDER.exists():
        print(f"[ERROR] Folder '{INPUT_FOLDER}' tidak ditemukan!")
        sys.exit(1)

    json_files = sorted(INPUT_FOLDER.glob("*.json"))
    if not json_files:
        print(f"[INFO] Tidak ada .json di '{INPUT_FOLDER}'."); sys.exit(0)

    OUTPUT_FOLDER.mkdir(parents=True, exist_ok=True)
    total_files   = len(json_files)
    total_batches = (total_files + BATCH_SIZE - 1) // BATCH_SIZE

    print(f"  Input   : {INPUT_FOLDER.resolve()}")
    print(f"  Output  : {OUTPUT_FOLDER.resolve()}")
    print(f"  File    : {total_files}  |  Batch: {total_batches}  |  Model: {OPENAI_MODEL}")
    print(f"  Timeout : {API_TIMEOUT}s  |  Retry: {MAX_RETRIES}x  |  Backoff: {API_RETRY_DELAYS}")
    print(f"  Payload : maks {MAX_PAYLOAD_CHARS:,} char/batch\n")

    client = init_openai()
    batches = [json_files[i:i+BATCH_SIZE] for i in range(0, total_files, BATCH_SIZE)]
    total_success = total_fail = 0
    global_failed: list[FileValidationResult] = []
    start_time = time.time()

    # Hitung skip sebelum mulai (SKIP_EXISTING: file sudah ada + valid di output)
    if SKIP_EXISTING:
        total_skip = sum(
            1 for f in json_files
            if (OUTPUT_FOLDER / f.name).exists() and validate_file_pair(f.name).is_valid
        )
    else:
        total_skip = 0

    for batch_idx, batch in enumerate(batches, 1):
        print(f"+-- Batch {batch_idx}/{total_batches}  ({len(batch)} file) " + "-"*28)
        print(f"|   Mengirim ke OpenAI API...")
        t0 = time.time()
        ok, fail = await process_and_validate_batch(client, batch, global_failed)
        total_success += ok; total_fail += fail
        print(f"+-- Selesai {time.time()-t0:.1f}s  |  OK: {ok}  Gagal: {fail}\n")
        if batch_idx < total_batches:
            print(f"    Jeda {BATCH_DELAY}s...\n")
            await asyncio.sleep(BATCH_DELAY)

    elapsed = time.time() - start_time
    print("=" * 65)
    skip_str = f"  Skip: {total_skip}  |" if SKIP_EXISTING and total_skip > 0 else ""
    print(f"  Durasi: {elapsed:.0f}s  |  OK: {total_success}  Gagal: {total_fail}  |{skip_str}  Total: {total_files}")
    if global_failed:
        write_error_log(global_failed, {"total": total_files, "success": total_success, "fail": total_fail})
        print(f"  {len(global_failed)} file bermasalah → {ERROR_LOG_FILE}")
    else:
        print("  Semua file lolos validasi!")
        if ERROR_LOG_FILE.exists(): ERROR_LOG_FILE.unlink()
    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(main())
