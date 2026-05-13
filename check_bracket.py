"""
CHECK BRACKET — Validasi tanda kutip 「」dan " sesuai aslinya
Memastikan terjemahan tidak menambah/menghilangkan tanda kutip.
"""
import json
import glob
import os

INPUT_FOLDER  = r"input_json"
OUTPUT_FOLDER = r"json_id"

def get_bracket_info(text: str) -> dict:
    return {
        "open_jp":    text.startswith("「"),
        "close_jp":   text.endswith("」"),
        "open_quote": text.startswith('"'),
        "close_quote":text.endswith('"'),
    }

json_files       = sorted(glob.glob(os.path.join(INPUT_FOLDER, "*.json")))
total_files      = 0
files_with_issue = 0
total_issues     = 0

print("=" * 55)
print("  CHECK BRACKET  |  Validasi tanda kutip 「」")
print("=" * 55)

for input_path in json_files:
    base = os.path.basename(input_path)
    output_path = os.path.join(OUTPUT_FOLDER, base)

    if not os.path.exists(output_path):
        print(f"  ⚠ Skip {base} (file output tidak ditemukan)")
        continue

    total_files += 1

    with open(input_path,  "r", encoding="utf-8") as f:
        input_data  = json.load(f)
    with open(output_path, "r", encoding="utf-8") as f:
        output_data = json.load(f)

    file_issues = 0
    for i in range(min(len(input_data), len(output_data))):
        i_text = input_data[i].get("text",  "")
        o_text = output_data[i].get("text", "")

        i_br = get_bracket_info(i_text)
        o_br = get_bracket_info(o_text)

        if i_br != o_br:
            file_issues  += 1
            total_issues += 1
            print(f"  ❌ {base} [index {i}]")
            print(f"     Input  : {i_text[:80]}")
            print(f"     Output : {o_text[:80]}")

    if file_issues > 0:
        files_with_issue += 1
        print(f"  ⚠ {base}: {file_issues} masalah bracket")
    else:
        print(f"  ✅ {base}")

print()
print("=" * 55)
print(f"  Total file diperiksa : {total_files}")
print(f"  File bermasalah      : {files_with_issue}")
print(f"  Total bracket error  : {total_issues}")
if total_issues == 0:
    print("  ✅ Semua bracket OK!")
print("=" * 55)
