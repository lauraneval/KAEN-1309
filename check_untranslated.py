"""
CHECK UNTRANSLATED — Deteksi item yang masih dalam bahasa Jepang
Cari teks output yang mengandung karakter Jepang (hiragana/katakana/kanji).
"""
import json
import glob
import os
import re

OUTPUT_FOLDER = r"json_id"
INPUT_FOLDER  = r"input_json"

# Pola karakter Jepang
JP_PATTERN = re.compile(r'[\u3040-\u30FF\u4E00-\u9FFF\u3400-\u4DBF]')

# Karakter Jepang yang wajar dipertahankan (nama, onomatope, dll)
ALLOWED_PATTERN = re.compile(r'^[\u3040-\u30FF\u4E00-\u9FFF\s。、！？…「」『』・ー～\$\d]+$')

json_files   = sorted(glob.glob(os.path.join(OUTPUT_FOLDER, "*.json")))
total_files  = 0
total_issues = 0
files_issue  = 0

print("=" * 55)
print("  CHECK UNTRANSLATED  |  Deteksi teks belum diterjemahkan")
print("=" * 55)

for output_path in json_files:
    base = os.path.basename(output_path)
    input_path = os.path.join(INPUT_FOLDER, base)

    if not os.path.exists(input_path):
        continue

    total_files += 1

    with open(input_path,  "r", encoding="utf-8") as f:
        input_data  = json.load(f)
    with open(output_path, "r", encoding="utf-8") as f:
        output_data = json.load(f)

    file_issues = []
    for i in range(min(len(input_data), len(output_data))):
        i_text = input_data[i].get("text",  "")
        o_text = output_data[i].get("text", "")

        # Skip jika input juga tidak ada teks Jepang (sudah bersih)
        if not JP_PATTERN.search(i_text):
            continue

        # Cek apakah output masih mengandung Jepang
        if JP_PATTERN.search(o_text):
            # Bandingkan — jika output identik dengan input, belum diterjemahkan
            if o_text.strip() == i_text.strip():
                file_issues.append((i, i_text, o_text))

    if file_issues:
        files_issue  += 1
        total_issues += len(file_issues)
        print(f"  ❌ {base}: {len(file_issues)} item belum diterjemahkan")
        for idx, i_text, o_text in file_issues[:5]:  # tampilkan maks 5
            print(f"     [index {idx}] {i_text[:60]}")
        if len(file_issues) > 5:
            print(f"     ... dan {len(file_issues)-5} lainnya")
    else:
        print(f"  ✅ {base}")

print()
print("=" * 55)
print(f"  Total file diperiksa      : {total_files}")
print(f"  File dengan teks belum TL : {files_issue}")
print(f"  Total item belum TL       : {total_issues}")
if total_issues == 0:
    print("  ✅ Semua teks sudah diterjemahkan!")
print("=" * 55)
