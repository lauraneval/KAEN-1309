"""
PREPROCESSOR: .txt → .json
Konversi file script visual novel (format ◆KODE◆TEKS)
menjadi format JSON yang kompatibel dengan processor.py (Gemini batch).

Mengadopsi logika clean_text dan deteksi dialog dari formattor.py.

Input  : input/message.txt
Output : input_json/message.json  (atau dipecah jika SPLIT_SIZE di-set)
"""

import json
import os
import re
from pathlib import Path

# ═══════════════════════════════════════════════════
# KONFIGURASI
# ═══════════════════════════════════════════════════

INPUT_FILE    = Path("input/jp/message.txt")
OUTPUT_FOLDER = Path("input_json")
SPLIT_SIZE    = 100  # None = 1 file, angka = pecah per N entry

# ═══════════════════════════════════════════════════
# TEXT CLEANER  (diadopsi dari formattor.py)
# ═══════════════════════════════════════════════════

def clean_text(text: str) -> str:
    """Konversi karakter khusus ke tag agar tidak rusak saat diterjemahkan."""
    text = text.replace("\\n ", "<BR> ")
    text = text.replace("\\n", "<BR>")
    text = text.replace("\n", "<BRn>")
    text = text.replace("\r", "<BRr>")
    text = text.replace("\u3000", "<FWSP>")
    return text

# ═══════════════════════════════════════════════════
# PARSER
# ═══════════════════════════════════════════════════

LINE_PATTERN = re.compile(r'^◆(\w+)◆(.*)', flags=re.DOTALL)


def detect_type(entry_id: str, text: str, in_dialog: bool) -> str:
    """
    Deteksi type entry:
    - Prefix B → selalu "choice"
    - Prefix C → "dialog" jika ada kutip Jepang atau sedang dalam blok dialog,
                 "narration" jika tidak
    """
    if entry_id.startswith("B"):
        return "choice"
    if in_dialog or "「" in text:
        return "dialog"
    return "narration"


def parse_txt(filepath: Path) -> list[dict]:
    entries   = []
    skipped   = 0
    in_dialog = False

    with open(filepath, "r", encoding="utf-8") as f:
        lines = f.readlines()

    for lineno, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip("\n")

        if not line.strip():
            continue

        # Lewati baris ◇ (source/original)
        if line.startswith("◇"):
            skipped += 1
            continue

        # Proses baris ◆
        match = LINE_PATTERN.match(line)
        if not match:
            print(f"  [WARN] Baris {lineno} tidak dikenali: {line[:60]}")
            continue

        entry_id, raw_text = match.groups()
        text = clean_text(raw_text)

        # Deteksi blok dialog (diadopsi dari formattor.py)
        has_open  = "「" in text
        has_close = "」" in text

        if has_open and not has_close:
            in_dialog = True
        elif has_close:
            in_dialog = False

        entry_type = detect_type(entry_id, text, in_dialog)

        entries.append({
            "id":      entry_id,
            "type":    entry_type,
            "text":    text
        })

    print(f"  Baris ◇ dilewati  : {skipped}")
    print(f"  Entry berhasil    : {len(entries)}")
    return entries


def save_json(entries: list[dict], output_folder: Path, split_size):
    output_folder.mkdir(parents=True, exist_ok=True)

    if split_size is None:
        out_path = output_folder / "message.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        print(f"  Output            : {out_path}  ({len(entries)} entry)")
    else:
        chunks = [entries[i:i+split_size] for i in range(0, len(entries), split_size)]
        for idx, chunk in enumerate(chunks, start=1):
            out_path = output_folder / f"message_{idx:03d}.json"
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(chunk, f, ensure_ascii=False, indent=2)
            print(f"  Output [{idx:03d}]       : {out_path}  ({len(chunk)} entry)")
        print(f"  Total file        : {len(chunks)}")


def main():
    print("=" * 55)
    print("  PREPROCESSOR  |  .txt → .json")
    print("=" * 55)

    if not INPUT_FILE.exists():
        print(f"[ERROR] File tidak ditemukan: {INPUT_FILE}")
        return

    print(f"  Input  : {INPUT_FILE.resolve()}")
    print(f"  Output : {OUTPUT_FOLDER.resolve()}")
    print(f"  Split  : {SPLIT_SIZE if SPLIT_SIZE else 'tidak (1 file)'}")
    print()

    entries = parse_txt(INPUT_FILE)

    if not entries:
        print("[WARN] Tidak ada entry yang berhasil diparsing.")
        return

    save_json(entries, OUTPUT_FOLDER, SPLIT_SIZE)

    print()
    print("✅ Preprocessing selesai! Siap diproses oleh processor.py")
    print("=" * 55)


if __name__ == "__main__":
    main()
