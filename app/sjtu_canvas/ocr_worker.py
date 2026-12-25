"""Run Tesseract in its language directory so paths passed to native code are ASCII."""

import sys
import tesserocr as tess


def main():
    _, width, height, layout, lang = sys.argv
    w, h = int(width), int(height)
    if not (w > 0 and h > 0 and w * h <= 24000000):
        raise ValueError("invalid dimensions")
    pixels = sys.stdin.buffer.read(w * h * 3 + 1)
    if len(pixels) != w * h * 3:
        raise ValueError("unexpected length")
    mode = tess.PSM.SINGLE_LINE if layout == "line" else tess.PSM.AUTO
    with tess.PyTessBaseAPI(path="./", lang=lang, psm=mode) as engine:
        engine.SetImageBytes(pixels, w, h, 3, w * 3)
        if not engine.Recognize(timeout=25000):
            raise RuntimeError("OCR timeout")
        sys.stdout.buffer.write(engine.GetUTF8Text().encode("utf-8"))


if __name__ == "__main__":
    main()
