import base64
import io
import os
from typing import Optional, Tuple

import fitz  # PyMuPDF
from flask import Flask, jsonify, request
from PIL import Image, ImageStat

app = Flask(__name__)

MAX_PDF_BYTES = int(os.environ.get("MAX_PDF_BYTES", "12000000"))
EXTRACTOR_SECRET = os.environ.get("EXTRACTOR_SECRET", "").strip()


def check_secret() -> bool:
    if not EXTRACTOR_SECRET:
        return True
    return request.headers.get("X-Extractor-Secret", "") == EXTRACTOR_SECRET


def is_not_blank(img: Image.Image) -> bool:
    try:
        small = img.convert("L").resize((40, 40))
        stat = ImageStat.Stat(small)
        # enough contrast
        return (stat.var[0] or 0) > 25
    except Exception:
        return True


def image_score(width: int, height: int) -> float:
    if width < 80 or height < 80:
        return -1

    ratio = width / float(height)
    if ratio < 0.45 or ratio > 2.05:
        return -1

    area = width * height
    square_bonus = 1.0 - min(abs(1.0 - ratio), 1.0) * 0.30
    return area * square_bonus


def image_to_data_url(img_bytes: bytes) -> Optional[str]:
    try:
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        if not is_not_blank(im):
            return None

        w, h = im.size
        max_side = 600
        if max(w, h) > max_side:
            im.thumbnail((max_side, max_side), Image.LANCZOS)

        out = io.BytesIO()
        im.save(out, format="JPEG", quality=88, optimize=True)
        b = out.getvalue()

        if len(b) > 900_000:
            return None

        return "data:image/jpeg;base64," + base64.b64encode(b).decode("ascii")
    except Exception:
        return None


def extract_best_embedded_image(pdf_bytes: bytes) -> Tuple[Optional[str], dict]:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    best = None
    checked = 0
    candidates = []

    for page_index in range(len(doc)):
        page = doc[page_index]
        images = page.get_images(full=True)

        for img_index, img in enumerate(images):
            checked += 1
            xref = img[0]

            try:
                pix = fitz.Pixmap(doc, xref)
                if pix.alpha:
                    pix = fitz.Pixmap(fitz.csRGB, pix)

                width, height = pix.width, pix.height
                score = image_score(width, height)
                if score <= 0:
                    continue

                img_bytes = pix.tobytes("jpg")
                data_url = image_to_data_url(img_bytes)
                if not data_url:
                    continue

                item = {
                    "page": page_index + 1,
                    "index": img_index,
                    "width": width,
                    "height": height,
                    "score": score,
                    "photoUrl": data_url,
                }

                candidates.append({
                    "page": page_index + 1,
                    "index": img_index,
                    "width": width,
                    "height": height,
                    "score": score,
                })

                if best is None or score > best["score"]:
                    best = item

            except Exception:
                continue

    doc.close()

    if not best:
        return None, {
            "method": "embedded_images",
            "checked": checked,
            "candidates": candidates,
            "message": "Nessuna immagine incorporata adatta trovata",
        }

    return best["photoUrl"], {
        "method": "embedded_images",
        "checked": checked,
        "candidates": candidates,
        "selected": {
            "page": best["page"],
            "index": best["index"],
            "width": best["width"],
            "height": best["height"],
            "score": best["score"],
        },
    }


def render_crop_fallback(pdf_bytes: bytes) -> Tuple[Optional[str], dict]:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    if len(doc) == 0:
        doc.close()
        return None, {"method": "page_render_crop", "message": "PDF vuoto"}

    page = doc[0]
    mat = fitz.Matrix(2, 2)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    w, h = img.size

    # common CV portrait positions
    boxes = [
        (0, 0, int(w * 0.35), int(h * 0.35)),
        (int(w * 0.65), 0, w, int(h * 0.35)),
        (0, 0, int(w * 0.45), int(h * 0.45)),
        (int(w * 0.55), 0, w, int(h * 0.45)),
    ]

    best_url = None
    best_box = None
    best_score = -1

    for box in boxes:
        crop = img.crop(box)
        cw, ch = crop.size
        score = image_score(cw, ch)
        if score <= 0:
            continue
        if not is_not_blank(crop):
            continue

        out = io.BytesIO()
        crop.thumbnail((600, 600), Image.LANCZOS)
        crop.save(out, format="JPEG", quality=88, optimize=True)
        b = out.getvalue()
        if len(b) >= 900_000:
            continue

        if score > best_score:
            best_score = score
            best_box = box
            best_url = "data:image/jpeg;base64," + base64.b64encode(b).decode("ascii")

    doc.close()

    if not best_url:
        return None, {"method": "page_render_crop", "message": "Fallback crop non riuscito"}

    return best_url, {
        "method": "page_render_crop",
        "selected_box": best_box,
        "message": "Fallback crop pagina usato",
    }


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "oneway-photo-extractor", "version": "1.1"})


@app.post("/extract-photo")
def extract_photo():
    if not check_secret():
        return jsonify({"ok": False, "error": "Unauthorized"}), 401

    data = request.get_json(silent=True) or {}
    b64 = data.get("base64", "")

    if not b64:
        return jsonify({"ok": False, "error": "Campo base64 mancante"}), 400

    try:
        pdf_bytes = base64.b64decode(b64)
    except Exception:
        return jsonify({"ok": False, "error": "base64 non valido"}), 400

    if len(pdf_bytes) > MAX_PDF_BYTES:
        return jsonify({"ok": False, "error": f"PDF troppo grande: {len(pdf_bytes)} bytes"}), 413

    try:
        photo_url, info = extract_best_embedded_image(pdf_bytes)
        if photo_url:
            return jsonify({"ok": True, "photoUrl": photo_url, "info": info})

        photo_url, fallback_info = render_crop_fallback(pdf_bytes)
        if photo_url:
            return jsonify({
                "ok": True,
                "photoUrl": photo_url,
                "info": fallback_info,
                "warning": "Usato fallback crop pagina, non immagine incorporata",
            })

        return jsonify({"ok": False, "error": "Nessuna foto estratta", "info": info}), 422

    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
