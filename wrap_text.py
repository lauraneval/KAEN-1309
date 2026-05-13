import textwrap
import re

# Input and output files
input_file = "output/message.txt"                # translated script file
output_file = "output/message_wrapped.txt"       # wrapped script output file

MAX_WIDTH = 80  # maximum characters per line (adjust as needed)

def wrap_line(line: str, width: int) -> str:
    """
    Wrap lines starting with ◆...◆ to include \n at the specified width,
    but do not break words in the middle.
    Lines starting with ◇ remain unchanged.
    """
    if line.startswith("◆"):
        # separate prefix and content
        m = re.match(r'(◆\w+◆)(.*)', line)
        if not m:
            return line  # format not matched
        prefix, content = m.groups()

        content = content.strip()
        if not content:
            return line

        # wrap text without splitting words
        wrapped = "\\n".join(textwrap.wrap(content, width=width))
        return f"{prefix}{wrapped}"
    else:
        # non-◆ lines stay the same
        return line

def main():
    with open(input_file, "r", encoding="utf-8") as f:
        lines = [l.rstrip("\n") for l in f]

    result = []
    for line in lines:
        if line.strip():
            result.append(wrap_line(line, MAX_WIDTH))
        else:
            result.append(line)

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(result))

    print(f"✅ Wrapped file created → {output_file}")

if __name__ == "__main__":
    main()
