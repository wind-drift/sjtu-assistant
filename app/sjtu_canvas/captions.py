"""Normalize existing captions only; never starts ASR or accesses media streams."""

from __future__ import annotations

import html
import math
import re

from .core import CanvasError


def timestamp(value) -> float:
    if isinstance(value, bool):
        raise TypeError("Boolean is not a timestamp")
    if isinstance(value, (float, int)):
        result = float(value)
    else:
        parts = str(value).strip().replace(",", ".").split(":")
        if len(parts) > 3:
            raise ValueError("Invalid timestamp")
        result = 0.0
        for part in parts:
            result = result * 60 + float(part)
    if not math.isfinite(result) or result < 0:
        raise ValueError("Invalid timestamp")
    return round(result, 3)


def clean_text(value: str) -> str:
    # Only caption formatting tags; preserve code examples such as <stdio.h>.
    value = re.sub(
        r"</?(?:b|i|u|c(?:\.[^ >]+)?|v(?: [^>]+)?|lang(?: [^>]+)?|ruby|rt)>|<\d\d:\d\d[^>]*>",
        "",
        value,
    )
    return html.unescape(value).strip()


def normalize(payload, format: str) -> list[dict]:
    try:
        if format in ("vtt", "srt"):
            text = (
                str(payload).lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
            )
            rows = []
            for block in re.split(r"\n\s*\n", text):
                lines = block.strip().splitlines()
                if not lines or lines[0].startswith(
                    ("NOTE", "STYLE", "REGION", "WEBVTT")
                ):
                    continue
                timing = next(
                    (i for i, line in enumerate(lines) if "-->" in line), None
                )
                if timing is None:
                    continue
                match = re.fullmatch(r"\s*(\S+)\s+-->\s+(\S+)(?:\s+.*)?", lines[timing])
                if not match:
                    raise ValueError("Invalid timing line")
                rows.append(
                    {
                        "start": match[1],
                        "end": match[2],
                        "text": "\n".join(lines[timing + 1 :]),
                    }
                )
            if not rows and text.strip() not in ("", "WEBVTT"):
                raise ValueError("No valid caption cues")
        else:
            if isinstance(payload, dict):
                rows = next(
                    (
                        payload[k]
                        for k in (
                            "courseTransferEsDtoList",
                            "beforeAssemblyList",
                            "segments",
                            "cues",
                            "subtitles",
                        )
                        if isinstance(payload.get(k), list)
                    ),
                    None,
                )
                if rows is None:
                    raise ValueError("Unknown caption JSON")
            elif isinstance(payload, list):
                rows = payload
            else:
                raise ValueError("Unknown caption JSON")
        result = []
        for row in rows:
            if not isinstance(row, dict):
                raise TypeError("Invalid caption cue")
            if "bg" in row and "ed" in row:
                start, end = (
                    timestamp(float(row["bg"]) / 1000),
                    timestamp(float(row["ed"]) / 1000),
                )
            else:
                start, end = timestamp(row["start"]), timestamp(row["end"])
            text = row.get("res", row.get("text", row.get("content")))
            if not isinstance(text, str) or end < start:
                raise ValueError("Invalid caption text or timing")
            result.append(
                {"start_seconds": start, "end_seconds": end, "text": clean_text(text)}
            )
        return sorted(
            result, key=lambda cue: (cue["start_seconds"], cue["end_seconds"])
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        raise CanvasError(
            "invalid_captions",
            "字幕已返回但格式或时间信息无法解析；未将其误报为没有字幕。",
        ) from None
