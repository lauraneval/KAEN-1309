"""
Scan a text file and report lines that contain more than one
Japanese quote symbol 「 and 」or other stmbol. Useful for 
debugging translation output to catch unexpected duplicated symbols.
"""

input_file = "output/message.txt"  # script file to check

with open(input_file, "r", encoding="utf-8") as f:
    lines = f.readlines()

for i, line in enumerate(lines, start=1):
    # Count symbols in this line
    symbol_a = line.count("「")
    symbol_b = line.count("」")

    # Show only lines that have >1 of either symbol
    if symbol_a > 1 or symbol_b > 1:
        print(f"Line {i}: 「={symbol_a}, 」={symbol_b} → {line.strip()}")
