import json
import re
import sys
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_PAGES = 200
MAX_TEXT_CHARS = 400_000


def parse_document(path, file_type):
    if file_type == "pdf":
        with path.open("rb") as source:
            reader = PdfReader(source, strict=False)
            if reader.is_encrypted:
                return {"error": "ENCRYPTED_PDF"}
            if len(reader.pages) > MAX_PAGES:
                return {"error": "PAGE_LIMIT"}
            blocks = []
            total = 0
            for number, page in enumerate(reader.pages, 1):
                text = page.extract_text() or ""
                total += len(text)
                if total > MAX_TEXT_CHARS:
                    return {"error": "TEXT_LIMIT"}
                blocks.append({"page": number, "section": None, "text": text})
        empty = "OCR_REQUIRED"
    else:
        text = path.read_text(encoding="utf-8-sig")
        if len(text) > MAX_TEXT_CHARS:
            return {"error": "TEXT_LIMIT"}
        if any(ord(char) < 32 and char not in "\r\n\t\f" for char in text):
            return {"error": "INVALID_TEXT"}
        blocks = []
        section = None
        lines = []
        for line in text.splitlines():
            heading = re.match(r"^ {0,3}#{1,6}\s+(.+)$", line) if file_type == "md" else None
            if heading:
                if lines:
                    blocks.append({"page": None, "section": section, "text": "\n".join(lines)})
                section = heading.group(1).strip(" #")[:180]
                lines = [section]
            else:
                lines.append(line)
        if lines:
            blocks.append({"page": None, "section": section, "text": "\n".join(lines)})
        empty = "EMPTY_TEXT"
    return {"blocks": blocks} if any(item["text"].strip() for item in blocks) else {"error": empty}


if __name__ == "__main__":
    try:
        result = parse_document(Path(sys.argv[1]), sys.argv[2])
    except (OSError, UnicodeError, ValueError, PdfReadError):
        result = {"error": "PARSE_FAILED"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
