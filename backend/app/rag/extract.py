"""Bounded parsers. PDFium runs outside the API process, without application secrets."""

import json
import os
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore

from app.core.errors import Problem

PARSERS = BoundedSemaphore(3)


def invalid(message: str) -> Problem:
    return Problem(422, "parse_error", message)


def structured(data: bytes):
    result = isolated("structured_reader.py", data, 12)
    if result.get("error"):
        raise invalid(result["error"])
    return result["title"], result["body"]


def html_text(data: bytes):
    return structured(b"H" + data)


def docx(data: bytes):
    return structured(b"D" + data)[1]


def isolated(script: str, data: bytes, timeout: int) -> dict:
    if not PARSERS.acquire(blocking=False):
        raise Problem(503, "parser_busy", "解析任务繁忙，请稍后重试")
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LANG")
        if key in os.environ
    }
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name(script))],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=env,
            check=True,
        )
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise invalid("采集或解析超时，请检查来源或拆分文件") from None
    except (ValueError, subprocess.SubprocessError):
        raise invalid("无法解析，请检查文件完整性或访问限制") from None
    finally:
        PARSERS.release()


def pages(name: str, data: bytes) -> list[tuple[int | None, str]]:
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        result = isolated("pdf_reader.py", data, 25)
        if error := result.get("error"):
            raise invalid(error)
        return [(i, text) for i, text in enumerate(result["pages"], 1)]
    if suffix == ".docx":
        text = docx(data)
    elif suffix in (".htm", ".html"):
        text = html_text(data)[1]
    else:
        text = data.decode("utf-8-sig")
    if not text.strip():
        raise invalid("附件没有可索引的文字")
    return [(None, text)]
