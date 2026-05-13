import re

input_file = "output/message.txt"  # script file to check

with open(input_file, "r", encoding="utf-8") as f:
    text = f.read()

# count total occurrences of symbols (not lines)
    """
    Count script symbols equal as writing symbols.
    Prefix ◇ define text in original script/message game data.
    Prefix ◆ define translated/writabel text.
    Translate only lines with the ◆ prefix.
    """
count_triangle = text.count("◇")
count_square = text.count("◆")
print("Total symbols ◇ :", count_triangle)
print("Total symbols ◆ :", count_square)
print("Difference (◆ - ◇):", count_square - count_triangle)
