# KAEN-1309
Kaguya Engine Visual Novel Translation Utilities

# Visual Novel Script Processing Tools

This repository contains a comprehensive set of Python scripts designed to translate and process script files extracted from **Kaguya Engine** visual novels. The pipeline covers the full translation workflow — from raw script extraction to final output validation — including preprocessing, AI-powered batch translation, post-processing, and quality checks.

---

## 🔧 Main Features

- ✅ **Script preprocessing** — Convert raw `.txt` scripts into structured JSON for batch translation
- ✅ **AI batch translation** — High-quality Japanese-to-Indonesian translation using the OpenAI GPT-4o-mini API with automatic retry, smart splitting, and validation
- ✅ **Script reconstruction** — Rebuild the original `.txt` format from translated JSON output
- ✅ **Translation validation** — Verify item count, bracket integrity, and untranslated content
- ✅ **Symbol counting** — Count and verify `◇`/`◆` write symbols in the script
- ✅ **Text wrapping** — Automatically insert `\n` at a configurable max width without breaking words
- ✅ **Extra symbol detection** — Detect lines with duplicate `「`, `」`, or other symbols
- ✅ **Symbol conversion** — Replace characters with game-supported encoding (`Shift_JIS`)

---

## 📂 Project Structure

```
KAEN-1309/
├── input/
│   └── jp/
│       └── message.txt        ← extracted raw script (Japanese)
├── input_json/                ← preprocessed JSON (output of convert.py)
├── json_id/                   ← translated JSON (output of translation_agent.py)
├── output/
│   └── hasil/
│       └── message.txt        ← final reconstructed script (Indonesian)
├── convert.py                 ← preprocessor: .txt → .json
├── translation_agent.py       ← AI batch translator (OpenAI GPT-4o-mini)
├── rollback.py                ← postprocessor: .json → .txt
├── check_count.py             ← validator: item count
├── check_bracket.py           ← validator: bracket integrity
├── check_untranslated.py      ← validator: untranslated text detection
├── translator.py              ← legacy translator with bracket handling (Google Translate)
├── write_symbol_check.py      ← symbol counter (◇/◆)
├── wrap_text.py               ← text wrapper
├── find_extra_symbols.py      ← duplicate symbol scanner
├── convert_symbols.py         ← symbol converter for game encoding
└── rollback.py                ← postprocessor
```

---

## 📂 Scripts Overview

### 🔄 Translation Pipeline (Recommended)

#### 1. `convert.py` — Preprocessor
Converts the raw Kaguya Engine script (`.txt`) into structured JSON files compatible with the batch translator.
- Parses only `◆` lines (writable/translatable lines), skipping `◇` source lines
- Detects entry type automatically: `choice` (prefix `B`), `dialog` (contains `「」`), or `narration`
- Replaces special characters with safe tags: `\n` → `<BR>`, `　` → `<FWSP>`
- Supports configurable chunk size (`SPLIT_SIZE`) to control JSON file size per batch

#### 2. `translation_agent.py` — AI Batch Translator
Translates structured JSON files from `input_json/` using the OpenAI GPT-4o-mini API, writing results to `json_id/`.
- Sends only the `text` field to the API (token-efficient payload)
- Automatically injects translations back into the original JSON structure
- **Smart COUNT_MISMATCH handling**: retries once, then splits the file into two halves and translates each part separately — recursively down to individual items if needed, ensuring no text is left untranslated
- **Unterminated JSON detection**: if the API response is cut off due to token limits, immediately triggers a file split rather than retrying with the same oversized payload
- Skips already-translated files on resume (`[SKIP]`)
- Writes an `error_log.txt` summarizing any files that could not be fully validated

#### 3. `rollback.py` — Postprocessor
Reconstructs the final `.txt` script from the translated JSON output.
- Preserves all `◇` lines exactly as in the original
- Replaces `◆` line content with the corresponding translation
- Restores safe tags back to original characters: `<BR>` → `\n`, `<FWSP>` → `　`
- Reports any IDs not found in the translation set

---

### ✅ Validation Scripts

#### 4. `check_count.py`
Validates that every output JSON file has the same number of items as the corresponding input JSON file.
- Reports any COUNT_MISMATCH with exact difference
- Summarizes total files checked, passed, and failed

#### 5. `check_bracket.py`
Validates that Japanese quotation marks (`「」`) and standard double quotes (`"`) are preserved correctly after translation.
- Compares opening/closing bracket presence between input and output at each index
- Reports exact index and text for any mismatch found

#### 6. `check_untranslated.py`
Detects output items whose text is still identical to the Japanese input.
- Scans for hiragana, katakana, and kanji in the output
- Flags items where output exactly matches input (untranslated)
- Displays up to 5 sample items per file, with a total count

---

### 🛠️ Utility Scripts

#### 7. `write_symbol_check.py`
Counts total `◇` and `◆` symbol occurrences in the script file and displays the difference.
> The count of `◇` and `◆` symbols must always be equal for a valid script.

#### 8. `wrap_text.py`
Wraps the content of `◆prefix◆` lines to a configurable maximum width (default: 80 characters) without breaking words. Inserts `\n` at wrap points.

#### 9. `find_extra_symbols.py`
Scans the output script for lines containing more than one `「` or `」` symbol. Prints the line number and symbol count for manual review.

#### 10. `convert_symbols.py`
Replaces characters in `◆prefix◆` lines with game-supported equivalents:
- `「` and `」` → `"`
- `―` → `-`

Optional punctuation rules (commented out by default) can be enabled as needed.

#### 11. `translator.py` *(Legacy)*
Line-by-line translator using Google Translate via `deep-translator`. Handles `\n` preservation and Japanese bracket restoration. Suitable for small files or quick tests.

---

## 📝 Full Pipeline Workflow

```
1. Extract game script
   └─ Use MsgTool from Kaguya_Tool to decode .bin → message.txt

2. Preprocess
   └─ python convert.py
      input/jp/message.txt → input_json/message_001.json, message_002.json, ...

3. Translate (AI batch)
   └─ python translation*.py
      input_json/*.json → json_id/*.json

4. Validate
   └─ python check_count.py
   └─ python check_bracket.py
   └─ python check_untranslated.py

5. Reconstruct
   └─ python rollback.py
      json_id/*.json → output/hasil/message.txt

6. Post-process (optional)
   └─ python wrap_text.py          (add line breaks)
   └─ python convert_symbols.py    (convert brackets/dashes)
   └─ python find_extra_symbols.py (check for duplicate symbols)
   └─ python write_symbol_check.py (verify ◇/◆ count)

7. Rebuild game data
   └─ Use Kaguya_Tool to re-encode message.txt → .bin
```

---

## ⚙️ Setup

### 1. Clone the repository
```bash
git clone https://github.com/lauraneval/KAEN-1309.git
cd KAEN-1309
```

### 2. Install dependencies
```bash
pip install openai aiofiles python-dotenv
```

For the legacy Google Translate translator:
```bash
pip install deep-translator
```

### 3. Configure API key
Create a `.env` file in the project root:
```env
OPENAI_API_KEY=sk-...
```

### 4. Prepare script files
- Place the extracted script in `input/jp/message.txt`
- Adjust folder paths in each script if your project structure differs

---

## 📦 Technologies Used

- `Python 3.10+`
- [openai](https://pypi.org/project/openai/) — GPT-4o-mini API client
- [aiofiles](https://pypi.org/project/aiofiles/) — Async file I/O
- [python-dotenv](https://pypi.org/project/python-dotenv/) — Environment variable management
- [deep-translator](https://pypi.org/project/deep-translator/) — Legacy Google Translate support
- Standard library: `re`, `json`, `asyncio`, `textwrap`, `time`, `pathlib`
- [.NET Desktop Runtime 5.0](https://dotnet.microsoft.com/en-us/download/dotnet/5.0) — Required by Kaguya_Tool

---

## 📄 License

This project is open-source and free to use for educational or personal purposes.
