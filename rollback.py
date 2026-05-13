"""
POSTPROCESSOR: .json (hasil terjemahan) → .txt
Rekonstruksi file script visual novel dari JSON hasil terjemahan
kembali ke format asli dengan baris ◇ (original) dan ◆ (terjemahan).

Input  : input/message.txt      ← file asli (referensi baris ◇)
         json_id/*.json          ← hasil terjemahan dari processor.py
Output : output/message.txt     ← file rekonstruksi final
"""

import json
import re
from pathlib import Path

# ═══════════════════════════════════════════════════
# KONFIGURASI
# ═══════════════════════════════════════════════════

ORIGINAL_FILE  = Path("input/jp/message.txt")
TRANSLATED_DIR = Path("json_id")
OUTPUT_FILE    = Path("output/hasil/message.txt")

# ═══════════════════════════════════════════════════
# TEXT RESTORER
# ═══════════════════════════════════════════════════

def restore_text(text: str) -> str:
    """Kembalikan tag ke karakter asli (kebalikan clean_text)."""
    text = text.replace("<BR> ", "\\n ")
    text = text.replace("<BR>", "\\n")
    text = text.replace("<BRn>", "\n")
    text = text.replace("<BRr>", "\r")
    text = text.replace("<FWSP>", "\u3000")
    return text

# ═══════════════════════════════════════════════════
# LOAD TERJEMAHAN
# ═══════════════════════════════════════════════════

DIAMOND_PATTERN = re.compile(r'^[◇◆](\w+)[◇◆](.*)', flags=re.DOTALL)


def load_translations(translated_dir: Path) -> dict[str, str]:
    """
    Muat semua JSON dari folder hasil terjemahan.
    Return: dict { id → translated_text }
    Support 1 file atau banyak file (message_001.json, dst.)
    """
    translations = {}
    json_files   = sorted(translated_dir.glob("*.json"))

    if not json_files:
        print(f"[ERROR] Tidak ada file .json di: {translated_dir}")
        return translations

    for jf in json_files:
        with open(jf, "r", encoding="utf-8") as f:
            data = json.load(f)
        for entry in data:
            entry_id   = str(entry.get("id", "")).strip()
            # Ambil translated_text dulu, fallback ke text
            entry_text = entry.get("translated_text") or entry.get("text", "")
            if entry_id:
                translations[entry_id] = entry_text

    print(f"  File JSON dimuat  : {len(json_files)} file")
    print(f"  Total terjemahan  : {len(translations)} entry")
    return translations

# ═══════════════════════════════════════════════════
# REKONSTRUKSI
# ═══════════════════════════════════════════════════

def reconstruct_txt(original_file: Path, translations: dict, output_file: Path):
    """
    Baca file asli baris per baris.
    - Baris ◇ → pertahankan apa adanya
    - Baris ◆ → ganti teks dengan terjemahan + restore tag
    """
    output_file.parent.mkdir(parents=True, exist_ok=True)

    hit       = 0
    miss      = 0
    untouched = 0
    result    = []

    with open(original_file, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\n")

            # Baris kosong
            if not line.strip():
                result.append(line)
                untouched += 1
                continue

            # Baris ◇ → pertahankan
            if line.startswith("◇"):
                result.append(line)
                untouched += 1
                continue

            # Baris ◆ → ganti dengan terjemahan
            if line.startswith("◆"):
                match = DIAMOND_PATTERN.match(line)
                if match:
                    entry_id = match.group(1)
                    if entry_id in translations:
                        translated = restore_text(translations[entry_id])
                        result.append(f"◆{entry_id}◆{translated}")
                        hit += 1
                    else:
                        # ID tidak ditemukan → pertahankan teks asli
                        result.append(line)
                        miss += 1
                        print(f"  [MISS] ID tidak ada di terjemahan: {entry_id}")
                else:
                    result.append(line)
                    untouched += 1
                continue

            # Baris lain
            result.append(line)
            untouched += 1

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(result))

    print(f"  Terjemahan masuk  : {hit} entry")
    print(f"  ID tidak ditemukan: {miss} entry (teks asli dipertahankan)")
    print(f"  Baris lain        : {untouched} baris")
    print(f"  Output            : {output_file.resolve()}")


def main():
    print("=" * 55)
    print("  POSTPROCESSOR  |  .json → .txt")
    print("=" * 55)

    if not ORIGINAL_FILE.exists():
        print(f"[ERROR] File asli tidak ditemukan: {ORIGINAL_FILE}")
        return

    if not TRANSLATED_DIR.exists():
        print(f"[ERROR] Folder terjemahan tidak ditemukan: {TRANSLATED_DIR}")
        return

    print(f"  Original : {ORIGINAL_FILE.resolve()}")
    print(f"  JSON dir : {TRANSLATED_DIR.resolve()}")
    print(f"  Output   : {OUTPUT_FILE.resolve()}")
    print()

    translations = load_translations(TRANSLATED_DIR)

    if not translations:
        print("[ERROR] Tidak ada data terjemahan yang berhasil dimuat.")
        return

    print()
    reconstruct_txt(ORIGINAL_FILE, translations, OUTPUT_FILE)

    print()
    print("✅ Postprocessing selesai!")
    print("=" * 55)


if __name__ == "__main__":
    main()
