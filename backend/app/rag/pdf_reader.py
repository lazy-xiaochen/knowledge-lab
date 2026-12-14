"""Single-use PDF reader. Neither renders pages nor executes embedded scripts."""

import json
import sys
from contextlib import closing

import pypdfium2 as pdf


def read_pdf():
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    with pdf.PdfDocument(sys.stdin.buffer.read()) as doc:
        if len(doc) > 500:
            return {"error": "PDF 超过 500 页，请拆分"}
        pages = []
        count = 0
        for page in doc:
            with closing(page), closing(page.get_textpage()) as text:
                count += text.count_chars()
                if count > 1_200_000:
                    return {"error": "PDF 文本过长，请拆分"}
                pages.append(
                    text.get_text_bounded().replace("\r\n", "\n").replace("\x00", "").strip()
                )
        if not any(pages):
            return {"error": "PDF 未提取到文字，可能为扫描件，请先进行 OCR"}
        return {"pages": pages}


if __name__ == "__main__":
    try:
        print(json.dumps(read_pdf()))
    except Exception:
        print(json.dumps({"error": "PDF 损坏、加密或超出解析限制"}))
