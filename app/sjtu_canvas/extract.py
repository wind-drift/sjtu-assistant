"""Bounded, local-only extraction. No macros, remote conversion, or paid OCR."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from .core import CanvasError


def line_layout(image):
    """Use single-line segmentation only for a wide, uninterrupted band of ink."""
    from PIL import ImageOps

    sample = image.convert("L")
    sample.thumbnail((1400, 1400))
    if sample.width < 2 or sample.height < 2:
        return False
    if (
        sum(
            sample.getpixel(p)
            for p in (
                (0, 0),
                (0, sample.height - 1),
                (sample.width - 1, 0),
                (sample.width - 1, sample.height - 1),
            )
        )
        < 512
    ):
        sample = ImageOps.invert(sample)
    ink = sample.point(lambda x: 255 if x < 165 else 0)
    bounds = ink.getbbox()
    if not bounds:
        return False
    crop = ink.crop(bounds)
    if crop.width < crop.height * 3 or crop.height < 6:
        return False
    rows = crop.getprojection()[1]
    return "0" * max(2, crop.height // 18) not in "".join(map(str, rows))


def ocr_image(image, language="chi_sim+eng") -> str:
    from resources_local import DATA
    from PIL import Image

    if any(
        not (DATA / (lang + ".traineddata")).is_file() for lang in language.split("+")
    ):
        raise CanvasError(
            "ocr_language_missing",
            "请在交大助手设置中安装中英文识别包，或运行 ocr-install。",
        )
    if image.width * image.height > 24_000_000:
        raise CanvasError("image_too_large", "图片超过 2400 万像素。")
    try:
        import subprocess, sys
        from common import env

        if image.mode in ("RGBA", "LA", "P"):
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        layout = "line" if line_layout(image) else "auto"
        worker = Path(__file__).with_name("ocr_worker.py")
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(worker),
                str(image.width),
                str(image.height),
                layout,
                language,
            ],
            cwd=DATA,
            env=env(),
            input=image.convert("RGB").tobytes(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=True,
        )
        return proc.stdout.decode("utf-8")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise CanvasError(
            "ocr_failed", "本地图片识别失败，请检查语言包或缩小图片。"
        ) from None


def check_archive(raw: bytes):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        items = z.infolist()
        if len(items) > 10000 or sum(x.file_size for x in items) > 200 * 1024 * 1024:
            raise CanvasError(
                "archive_too_large", "Office 文件解压后的内容过大，停止解析。"
            )


def extract(
    raw: bytes, filename: str, start: int = 0, count: int = 3, ocr: bool = False
) -> dict:
    start, count = max(0, start), max(1, min(count, 10))
    ext = Path(filename).suffix.lower()
    units, errors = [], []
    total = 0
    if raw.startswith(b"%PDF-"):
        ext = ".pdf"
    if ext == ".pdf":
        import pymupdf
        from PIL import Image

        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass:
                raise CanvasError("encrypted_file", "PDF 需要密码，请在原网站查看。")
            total = len(doc)
            for i in range(start, min(total, start + count)):
                page = doc[i]
                text = page.get_text()
                scanned = not text.strip()
                if scanned and ocr:
                    try:
                        pix = page.get_pixmap(
                            matrix=pymupdf.Matrix(1.8, 1.8), colorspace=pymupdf.csRGB
                        )
                        if pix.width * pix.height > 24_000_000:
                            raise CanvasError("image_too_large", "页面过大，停止 OCR。")
                        text = ocr_image(Image.open(io.BytesIO(pix.tobytes("png"))))
                    except CanvasError as e:
                        errors.append(
                            {"page": i + 1, "code": e.code, "message": e.message}
                        )
                elif scanned:
                    errors.append(
                        {
                            "page": i + 1,
                            "code": "ocr_required",
                            "message": "此页没有可提取文字，可设置 ocr=true 或使用 read_image。",
                        }
                    )
                units.append(
                    {
                        "page": i + 1,
                        "text": text,
                        "ocr_used": scanned and ocr and bool(text.strip()),
                    }
                )
    elif ext in (".docx", ".pptx", ".xlsx"):
        check_archive(raw)
        if ext == ".docx":
            from docx import Document

            doc = Document(io.BytesIO(raw))
            all_units = []
            for block in doc.iter_inner_content():
                if hasattr(block, "text"):
                    all_units.append(
                        {"paragraph": len(all_units) + 1, "text": block.text}
                    )
                else:
                    all_units.append(
                        {
                            "table": len(all_units) + 1,
                            "rows": [[c.text for c in row.cells] for row in block.rows],
                        }
                    )
            total = len(all_units)
            units = all_units[start : start + count]
        elif ext == ".pptx":
            from pptx import Presentation

            presentation = Presentation(io.BytesIO(raw))
            total = len(presentation.slides)

            def shape_text(shape):
                if shape.has_text_frame:
                    return shape.text
                if shape.has_table:
                    return "\n".join(
                        "\t".join(c.text for c in row.cells) for row in shape.table.rows
                    )
                if hasattr(shape, "shapes"):
                    return "\n".join(shape_text(x) for x in shape.shapes)
                return ""

            for i in range(start, min(total, start + count)):
                slide = presentation.slides[i]
                notes = (
                    slide.notes_slide.notes_text_frame.text
                    if slide.has_notes_slide
                    else ""
                )
                units.append(
                    {
                        "slide": i + 1,
                        "text": "\n".join(shape_text(s) for s in slide.shapes),
                        "notes": notes,
                    }
                )
            errors.append(
                {
                    "code": "images_not_ocr",
                    "message": "已读取文字、表格与备注；幻灯片内图片和图表的文字未 OCR。",
                }
            )
        else:
            from openpyxl import load_workbook

            book = load_workbook(
                io.BytesIO(raw), read_only=True, data_only=False, keep_links=False
            )
            try:
                # One unit is one worksheet row. The flat cursor can continue across sheets.
                total = sum(s.max_row or 0 for s in book.worksheets)
                skip, remaining = start, count
                for sheet in book.worksheets:
                    rows = sheet.max_row or 0
                    if skip >= rows:
                        skip -= rows
                        continue
                    for i, row in enumerate(
                        sheet.iter_rows(
                            min_row=skip + 1,
                            max_row=min(rows, skip + remaining),
                            max_col=min(sheet.max_column or 1, 256),
                            values_only=True,
                        ),
                        skip + 1,
                    ):
                        units.append(
                            {
                                "sheet": sheet.title,
                                "row": i,
                                "cells": [str(v) if v is not None else "" for v in row],
                            }
                        )
                        remaining -= 1
                    if (sheet.max_column or 0) > 256:
                        errors.append(
                            {
                                "code": "columns_truncated",
                                "sheet": sheet.title,
                                "message": "本次仅提取前 256 列。",
                            }
                        )
                    skip = 0
                    if remaining <= 0:
                        break
            finally:
                book.close()
    elif ext in (
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".tif",
        ".tiff",
    ) or raw.startswith((b"\x89PNG", b"\xff\xd8")):
        from PIL import Image

        total = 1
        if start == 0:
            image = Image.open(io.BytesIO(raw))
            if image.width * image.height > 24_000_000:
                raise CanvasError("image_too_large", "图片超过 2400 万像素。")
            if ocr:
                units = [{"image": 1, "text": ocr_image(image)}]
            else:
                units = [{"image": 1, "width": image.width, "height": image.height}]
                errors.append(
                    {
                        "code": "ocr_required",
                        "message": "使用 ocr=true 提取文字，或 read_image 查看图片。",
                    }
                )
    elif ext in (".vtt", ".srt"):
        from .captions import normalize

        try:
            caption_text = raw.decode("utf-8-sig")
        except UnicodeError:
            caption_text = raw.decode("gb18030")
        segments = normalize(caption_text, ext[1:])
        total = len(segments)
        units = segments[start : start + count]
    elif ext in (
        ".txt",
        ".md",
        ".csv",
        ".tsv",
        ".json",
        ".xml",
        ".html",
        ".htm",
        ".srt",
        ".vtt",
        ".py",
        ".c",
        ".cpp",
        ".java",
        ".r",
        ".tex",
        ".log",
    ):
        for encoding in ("utf-8-sig", "gb18030", "utf-16"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeError:
                continue
        else:
            raise CanvasError(
                "encoding_unknown", "无法确定文本编码，未返回替换字符伪装成完整正文。"
            )
        if ext in (".html", ".htm"):
            from .core import text_html

            text = text_html(text)
        chunks = [text[i : i + 8000] for i in range(0, len(text), 8000)]
        total = len(chunks)
        units = [
            {"chunk": i + 1, "text": chunks[i]}
            for i in range(start, min(total, start + count))
        ]
    else:
        raise CanvasError(
            "unsupported_format",
            "暂不解析此格式（包括旧版 .doc/.ppt/.xls、音视频和压缩包）；请在原网站查看。",
        )
    # Bound output. Do not silently drop oversized paragraph/table content.
    encoded = json.dumps(units, ensure_ascii=False)
    if len(encoded) > 100000:
        raise CanvasError(
            "output_too_large", "单元正文过长；请减小 count，或在原网站查看此超长单元。"
        )
    next_start = start + len(units) if start + len(units) < total else None
    return {
        "units": units,
        "total_units": total,
        "next_start": next_start,
        "errors": errors,
        "completeness": "partial" if next_start is not None or errors else "complete",
    }


def image_bytes(raw: bytes, filename: str, page: int = 1) -> bytes:
    from PIL import Image

    if raw.startswith(b"%PDF-"):
        import pymupdf

        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or not 1 <= page <= len(doc):
                raise CanvasError("invalid_page", "PDF 需要密码或页码超出范围。")
            p = doc[page - 1]
            scale = min(1.8, 1600 / max(p.rect.width, p.rect.height))
            image = Image.open(
                io.BytesIO(
                    p.get_pixmap(
                        matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB
                    ).tobytes("png")
                )
            )
    else:
        image = Image.open(io.BytesIO(raw))
        if image.width * image.height > 24_000_000:
            raise CanvasError("image_too_large", "图片超过 2400 万像素。")
    image.thumbnail((1600, 1600))
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return out.getvalue()
