"""
CHECK COUNT — Validasi jumlah item input vs output
Cek apakah jumlah item di json_id sama dengan input_json.
"""
import json
import glob
import os

INPUT_FOLDER  = r"input_json"
OUTPUT_FOLDER = r"json_id"

json_files = sorted(glob.glob(os.path.join(INPUT_FOLDER, "*.json")))
errors = []
total  = len(json_files)

print("=" * 55)
print("  CHECK COUNT  |  input_json vs json_id")
print("=" * 55)

for input_path in json_files:
    base = os.path.basename(input_path)
    output_path = os.path.join(OUTPUT_FOLDER, base)

    if not os.path.exists(output_path):
        msg = f"FILE MISSING : {base}"
        print(f"  ❌ {msg}")
        errors.append(msg)
        continue

    with open(input_path,  "r", encoding="utf-8") as f:
        input_data  = json.load(f)
    with open(output_path, "r", encoding="utf-8") as f:
        output_data = json.load(f)

    len_in  = len(input_data)
    len_out = len(output_data)

    if len_in == len_out:
        print(f"  ✅ {base}: {len_in} item")
    else:
        msg = f"COUNT MISMATCH : {base}  (input={len_in}, output={len_out}, selisih={abs(len_in-len_out)})"
        print(f"  ❌ {msg}")
        errors.append(msg)

print()
print("=" * 55)
print(f"  Total file   : {total}")
print(f"  Bermasalah   : {len(errors)}")
print(f"  OK           : {total - len(errors)}")
if errors:
    print()
    print("  === File Bermasalah ===")
    for e in errors:
        print(f"  • {e}")
else:
    print("  ✅ Semua file OK!")
print("=" * 55)
