"""Bounded document/image decoder. No credentials, source URLs, network or execution."""

import base64
import csv
import io
import json
import re
import socket
import sys
import zipfile
from pathlib import Path

MAX_TEXT = 1_000_000


def sandbox():
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except ImportError:
        pass

    def deny(*args, **kwargs):
        raise OSError("network disabled")

    socket.socket = deny
    socket.create_connection = deny


def image(data):
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 20_000_000
    with Image.open(io.BytesIO(data)) as original:
        if original.width * original.height > 20_000_000:
            raise ValueError()
        original.seek(0)
        img = ImageOps.exif_transpose(original)
        original_size = list(img.size)
        img.thumbnail((2048, 2048))
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.info.clear()
        out = io.BytesIO()
        img.save(out, format="PNG")
        mime = "image/png"
        if out.tell() > 4 * 1024**2:
            out = io.BytesIO()
            img.convert("RGB").save(out, format="JPEG", quality=80)
            mime = "image/jpeg"
        if out.tell() > 4 * 1024**2:
            raise ValueError()
        return {
            "ok": True,
            "data": base64.b64encode(out.getvalue()).decode(),
            "mime": mime,
            "original_size": original_size,
            "returned_size": list(img.size),
            "first_frame_only": True,
        }


def xml_root(archive, name):
    from defusedxml.ElementTree import fromstring

    return fromstring(archive.read(name))


def xml_text(root):
    return " ".join(
        node.text or "" for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "t"
    )


def office(data, suffix):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 10000 or sum(e.file_size for e in entries) > 80 * 1024**2:
            raise ValueError()
        if any(
            e.file_size > 20 * 1024**2
            or (e.file_size > 1024**2 and e.file_size > max(1, e.compress_size) * 200)
            for e in entries
        ):
            raise ValueError()
        names = set(archive.namelist())
        if suffix == ".docx":
            root = xml_root(archive, "word/document.xml")
            paragraphs = [xml_text(n) for n in root.iter() if n.tag.endswith("}p")]
            text = "\n".join(paragraphs)
            return text[:MAX_TEXT], {"extraction_truncated": len(text) > MAX_TEXT}
        if suffix == ".pptx":
            slides = sorted(
                (n for n in names if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", n)),
                key=lambda n: int(re.search(r"slide([0-9]+)", n)[1]),
            )
            output = []
            for i, name in enumerate(slides[:200]):
                output.append(f"[幻灯片 {i + 1}]\n" + xml_text(xml_root(archive, name)))
            text = "\n\n".join(output)
            return text[:MAX_TEXT], {
                "slides": len(slides),
                "processed_slides": min(200, len(slides)),
                "extraction_truncated": len(slides) > 200 or len(text) > MAX_TEXT,
            }
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [xml_text(n) for n in xml_root(archive, "xl/sharedStrings.xml")]
        sheets = sorted(
            n for n in names if re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml", n)
        )
        result, total = [], 0
        for name in sheets[:100]:
            result.append("[" + name.rsplit("/", 1)[-1] + "]")
            for row in xml_root(archive, name).iter():
                if not row.tag.endswith("}row"):
                    continue
                cells = []
                for cell in row:
                    value = next(
                        (n.text or "" for n in cell if n.tag.endswith("}v")), ""
                    )
                    if cell.get("t") == "s" and value.isdigit():
                        value = shared[int(value)] if int(value) < len(shared) else ""
                    elif cell.get("t") == "inlineStr":
                        value = xml_text(cell)
                    # Formula cached values only; formula expressions are never evaluated.
                    cells.append(cell.get("r", "") + ":" + value)
                line = "\t".join(cells)
                result.append(line)
                total += len(line) + 1
                if total >= MAX_TEXT:
                    return "\n".join(result)[:MAX_TEXT], {"extraction_truncated": True}
        text = "\n".join(result)
        return text[:MAX_TEXT], {
            "sheets": len(sheets),
            "processed_sheets": min(100, len(sheets)),
            "extraction_truncated": len(sheets) > 100 or len(text) > MAX_TEXT,
        }


def document(data, suffix, mime, offset, limit):
    details = {}
    supported = True
    if suffix == ".pdf" or data.startswith(b"%PDF-"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            return {
                "ok": False,
                "error": "encrypted_document",
                "message": "不读取加密 PDF。",
            }
        texts, size, scanned = [], 0, False
        for i, page in enumerate(reader.pages):
            if i >= 200 or size >= MAX_TEXT:
                break
            text = page.extract_text() or ""
            if not text.strip():
                scanned = True
            chunk = f"[第 {i + 1} 页]\n{text}"
            texts.append(chunk)
            size += len(chunk)
        text = "\n\n".join(texts)[:MAX_TEXT]
        details = {
            "pages": len(reader.pages),
            "processed_pages": len(texts),
            "needs_vision": scanned,
            "extraction_truncated": len(texts) < len(reader.pages) or size > MAX_TEXT,
        }
    elif suffix in {".docx", ".xlsx", ".pptx"}:
        text, details = office(data, suffix)
    elif suffix in {".txt", ".md", ".markdown", ".csv"} or mime.startswith("text/"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            text = data.decode("gb18030", errors="replace")
        if suffix == ".csv":
            text = "\n".join("\t".join(row) for row in csv.reader(io.StringIO(text)))
        details["extraction_truncated"] = len(text) > MAX_TEXT
        text = text[:MAX_TEXT]
    else:
        text = ""
        supported = False
    # Strip signed URL queries from extracted content too.
    text = re.sub(r"(https?://[^\s<>\"'?]+)\?[^\s<>\"']*", r"\1", text)
    end = min(len(text), offset + limit)
    return {
        "ok": True,
        "supported": supported,
        "text": text[offset:end],
        "offset": offset,
        "next_offset": end if end < len(text) else None,
        "extracted_characters": len(text),
        "truncated": end < len(text) or details.get("extraction_truncated", False),
        **details,
    }


def main():
    sandbox()
    try:
        kind, filename, suffix, mime, offset, limit = sys.argv[1:]
        data = Path(filename).read_bytes()
        if len(data) > 20 * 1024**2:
            raise ValueError()
        result = (
            image(data)
            if kind == "image"
            else document(data, suffix, mime, int(offset), int(limit))
        )
    except Exception:
        result = {
            "ok": False,
            "error": "parse_failed",
            "message": "文件无法在大小、时间或格式限制内安全解析。",
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
