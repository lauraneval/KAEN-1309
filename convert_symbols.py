import re

"""
Replace certain symbols in a text file with symbols supported by game encoding.
This script is useful for post-processing translated scripts so that
special characters are converted to supported characters.
"""

input_file = "output/message.txt"   # input script file to convert
output_file = "output/message_converted.txt"  # output converted script file

def convert_symbols(text: str) -> str:
    """
    Replace symbols only for lines starting with ◆...◆ to 
    supported symbol.
    """
    if text.startswith("◆"):
        # Separate prefix and content
        m = re.match(r'(◆\w+◆)(.*)', text)
        if not m:
            return text  # not matching expected format
        prefix, content = m.groups()

        content = content.strip()
        if not content:
            return text

        # Replace symbols inside content
        content = content.replace("「", '"').replace("」", '"').replace('―', "-")

        # Optional checks like adding period before/after can be added here.
        # Example (uncomment if needed):
        # content = re.sub(r'([^.!?-])」', r'\1.」', content)
        # if not content.endswith((".", "!", "?", "-", "」")):
        #     content = content + "."

        return f"{prefix}{content}"
    else:
        # Non-◆ lines stay as they are
        return text

def main():
    with open(input_file, "r", encoding="utf-8") as f:
        lines = [l.rstrip("\n") for l in f]

    # Process each line
    result = [convert_symbols(line) for line in lines]

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(result))

    print(f"✅ Symbols converted → {output_file}")

if __name__ == "__main__":
    main()
