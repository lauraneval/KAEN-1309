import re
import time
from deep_translator import GoogleTranslator

translator = GoogleTranslator(source="ja", target="id")
REPLACE_CHAR = "<BR>"  # temporary replacement character for \n

def translate_line(text: str) -> str:
    """
    Translate only lines with the ◆ prefix.
    Handle '\n' and Japanese quotes 「 」 accurately.
    """
    match = re.match(r'([◆]\w+[◆])(.*)', text)
    if not match:
        return text

    prefix, content = match.groups()

    if content.strip():
        # 1. DETEKSI KUTIP JEPANG: Cek apakah aslinya punya tanda kutip
        has_open_quote = '「' in content
        has_close_quote = '」' in content
        
        # Sembunyikan kutip Jepang agar Google tidak mengubahnya menjadi "
        temp_content = content.replace("「", "").replace("」", "")
        
        # 2. PECAH TEKS BERDASARKAN \n (Untuk mencegah \n hilang)
        parts = temp_content.split("\\n")
        
        translated_parts = []
        for part in parts:
            if part.strip():
                try:
                    trans = translator.translate(part)
                    if trans:
                        # Hapus tanda kutip " atau ' yang mungkin ditambahkan otomatis oleh Google
                        trans = trans.replace('"', '').replace("'", "")
                        translated_parts.append(trans)
                    else:
                        translated_parts.append(part)
                except Exception as e:
                    print(f"[ERROR] translation failed: {e}")
                    translated_parts.append(part)
            else:
                translated_parts.append(part)
                
            time.sleep(0.05) # Jeda agar tidak kena rate limit
            
        # 3. GABUNGKAN KEMBALI POTONGAN \n
        translated = "\\n".join(translated_parts)
        
        # 4. PASANG KEMBALI KUTIP JEPANGNYA
        if has_open_quote:
            translated = "「" + translated
            
        if has_close_quote:
            # Jika kalimat diakhiri dengan \n, pastikan kutip tutup berada SEBELUM \n
            if translated.endswith("\\n"):
                translated = translated[:-2] + "」\\n"
            else:
                translated = translated + "」"
                
        print(f"\n[DEBUG] JP : {content}")
        print(f"[DEBUG] ID : {translated}")
        return f"{prefix}{translated}"
        
    return text


def main():
    input_file = "input/jp/message.txt"   # readable script input file that will be translated
    output_file = "output/message.txt" # translation output file

    with open(input_file, "r", encoding="utf-8") as f:
        lines = f.readlines()

    total = len(lines)
    result = []

    for i, line in enumerate(lines, start=1):
        line = line.rstrip("\n")
        if line.strip():
            new_line = translate_line(line)
            result.append(new_line)
        else:
            result.append(line)

        percent = (i / total) * 100
        print(f"\rProgress: {percent:.2f}% ({i}/{total})", end="")

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(result))

    print(f"\n✅ Translation completed → {output_file}")


if __name__ == "__main__":
    main()
