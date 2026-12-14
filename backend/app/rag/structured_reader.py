"""Parse untrusted HTML or Office XML with an external wall-clock limit."""

import json
import re
import sys
from io import BytesIO
from zipfile import ZipFile

from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring


class ParseFailure(Exception):
    pass


def html_text(data: bytes) -> tuple[str, str]:
    if len(data) > 2_000_000:
        raise ParseFailure("HTML 超过 2 MB，请拆分")
    try:
        html = data.decode("utf-8-sig")
    except UnicodeError:
        try:
            html = data.decode("gb18030")
        except UnicodeError:
            raise ParseFailure("网页编码无法识别") from None
    if html.count("<") > 45000:
        raise ParseFailure("网页结构过于复杂，请导入正文")
    soup = BeautifulSoup(html, "html.parser")
    if soup.find("input", type="password") or soup.select_one(".g-recaptcha, .h-captcha"):
        raise ParseFailure("页面需要登录或验证")
    title = soup.title or soup.find("h1")
    heading = " ".join(" ".join(title.stripped_strings).split()) if title else ""
    for tag in soup.select(
        "script,style,noscript,template,nav,footer,aside,iframe,form,svg,head,[hidden],[aria-hidden=true],[role=navigation],.ad,.ads,.advertisement,.sidebar,.breadcrumb,.menu"
    ):
        tag.decompose()
    main = (
        soup.find("article")
        or soup.find("main")
        or soup.select_one("[role=main],.article-content,#content")
        or soup.body
        or soup
    )
    for tag in main.find_all(
        ["p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "td"]
    ):
        name = tag.name
        if name == "td":
            tag.insert_after(" ")
            continue
        prefix = "#" * int(name[1]) + " " if name.startswith("h") else "- " if name == "li" else ""
        tag.insert_before("\n" + prefix)
        tag.insert_after("\n")
    lines = [" ".join(line.split()) for line in main.get_text().splitlines() if line.strip()]
    body = "\n\n".join(lines).replace("\x00", "")
    if not body.strip():
        raise ParseFailure("没有可提取的静态正文，请检查页面或文件")
    return heading.strip()[:180], body


def docx(data: bytes) -> str:
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if (
                len(entries) > 1500
                or sum(i.file_size for i in entries) > 64 * 1024**2
                or any(
                    i.flag_bits & 1 or i.filename.lower().endswith("vbaproject.bin")
                    for i in entries
                )
                or archive.getinfo("word/document.xml").file_size > 8 * 1024**2
                or archive.getinfo("[Content_Types].xml").file_size > 512_000
                or b"wordprocessingml.document.main+xml" not in archive.read("[Content_Types].xml")
            ):
                raise ValueError
            tree = fromstring(archive.read("word/document.xml"), forbid_dtd=True)
        lines = []
        for para in tree.iter(ns + "p"):
            text = "".join(t.text or "" for t in para.iter(ns + "t")).strip()
            if not text:
                continue
            style = para.find("./" + ns + "pPr/" + ns + "pStyle")
            match = (
                re.fullmatch(r"(?:Heading|标题)\s*([1-6])", style.get(ns + "val", ""), re.I)
                if style is not None
                else None
            )
            prefix = (
                "#" * int(match[1]) + " "
                if match
                else "- "
                if para.find(".//" + ns + "numPr") is not None
                else ""
            )
            lines.append(prefix + text)
        return "\n\n".join(lines)
    except Exception:
        raise ParseFailure("DOCX 损坏、加密、内容超限或格式不受支持") from None


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2, 384 * 1024**2))
    try:
        data = sys.stdin.buffer.read()
        title, body = html_text(data[1:]) if data[:1] == b"H" else ("", docx(data[1:]))
        if len(body) > 1_200_000:
            raise ParseFailure("文件正文过长，请拆分")
        print(json.dumps({"title": title, "body": body}))
    except ParseFailure as exc:
        print(json.dumps({"error": str(exc)}))
