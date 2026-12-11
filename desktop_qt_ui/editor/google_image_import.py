"""Import a Google Translate image as a native, independently editable project.

Google's public website exports raster pixels, not text layers. Local OCR
reconstructs candidates; the user reviews which regions to replace. The
downloaded raster remains the source, and unselected pixels stay untouched.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import shutil
import statistics
import tempfile
from dataclasses import dataclass
from pathlib import Path

GOOGLE_IMAGES_URL = "https://translate.google.com/?sl=auto&tl=vi&op=images"


@dataclass(frozen=True)
class TextRegion:
    text: str
    boxes: tuple[tuple[int, int, int, int], ...]
    confidence: float = 0.0

    @property
    def bounds(self):
        return (
            min(b[0] for b in self.boxes), min(b[1] for b in self.boxes),
            max(b[2] for b in self.boxes), max(b[3] for b in self.boxes),
        )


def find_tesseract() -> str | None:
    """Do not install anything or invoke a shell; use local Tesseract only."""
    choices = [
        os.environ.get("MANGAEDITOR_TESSERACT"),
        shutil.which("tesseract"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "Tesseract-OCR", "tesseract.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs",
                     "Tesseract-OCR", "tesseract.exe"),
    ]
    return next((p for p in choices if p and os.path.isfile(p)), None)


def _union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def parse_tesseract_tsv(tsv: str, width: int, height: int) -> list[TextRegion]:
    """Join words on each OCR line, then cautiously join adjacent dialogue lines."""
    lines = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        try:
            if int(row["level"]) != 5:
                continue
            word = (row["text"] or "").strip()
            conf = float(row["conf"])
            if not word or conf < 20:
                continue
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            box = (max(0, x), max(0, y), min(width, x+w), min(height, y+h))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            key = tuple(row[k] for k in ("page_num", "block_num", "par_num", "line_num"))
            lines.setdefault(key, []).append((box, word, conf))
        except (KeyError, TypeError, ValueError):
            continue
    groups = []
    ordered = sorted(lines.values(), key=lambda line: (_union([x[0] for x in line])[1],
                                                       _union([x[0] for x in line])[0]))
    for line in ordered:
        line.sort(key=lambda w: w[0][0])
        box = _union([x[0] for x in line])
        text = " ".join(x[1] for x in line)
        confidence = statistics.mean(x[2] for x in line)
        match = None
        best = float("inf")
        for group in groups:
            prev = group[-1][0]
            h1, h2 = prev[3]-prev[1], box[3]-box[1]
            w1, w2 = prev[2]-prev[0], box[2]-box[0]
            gap = box[1]-prev[3]
            overlap = min(prev[2], box[2])-max(prev[0], box[0])
            offset = abs((prev[0]+prev[2]-box[0]-box[2])/2)
            if (-0.2*min(h1,h2) <= gap <= 0.9*max(h1,h2)
                    and overlap >= 0.45*min(w1,w2)
                    and offset <= 0.35*max(w1,w2)
                    and 0.55 <= h2/h1 <= 1.8):
                score = abs(gap)+offset
                if score < best:
                    match, best = group, score
        if match is None:
            groups.append([(box, text, confidence)])
        else:
            match.append((box, text, confidence))
    return [TextRegion("\n".join(x[1] for x in group),
                       tuple(x[0] for x in group),
                       statistics.mean(x[2] for x in group))
            for group in groups]


def _region_payload(region: TextRegion, image, mask):
    import cv2
    import numpy as np

    height, width = image.shape[:2]
    boxes = []
    for left, top, right, bottom in region.boxes:
        l, t, r, b = max(0,left), max(0,top), min(width,right), min(height,bottom)
        if r <= l or b <= t:
            raise ValueError("Ô chữ nằm ngoài ảnh")
        boxes.append((l,t,r,b))
    l,t,r,b = _union(boxes)
    cx, cy = (l+r)/2, (t+b)/2
    heights = [b-t for l,t,r,b in boxes]
    if len(boxes) == 1:
        # A manually drawn dialogue rectangle may contain several lines.
        # Avoid treating the entire speech balloon's height as font size.
        lines = max(1, len(region.text.splitlines()))
        h = heights[0]
        if lines > 1:
            heights = [h / lines]
        elif h > 0.65 * (r-l):
            heights = [min(h, max(8, (r-l)/5))]
    size = max(8, round(statistics.median(heights)*1.12))
    # Estimate contrast from the border outside the text. This is not exact
    # Google font identification; use a normal editable sans-serif fallback.
    margin = max(2, size//5)
    roi = image[max(0,t-margin):min(height,b+margin), max(0,l-margin):min(width,r+margin)]
    gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
    border = np.concatenate((gray[0,:], gray[-1,:], gray[:,0], gray[:,-1]))
    dark_bg = float(np.median(border)) < 128
    fg = "#ffffff" if dark_bg else "#000000"
    for x1,y1,x2,y2 in boxes:
        pad = max(1, min(4, round((y2-y1)*0.12)))
        # Mask ONLY selected OCR lines (or the explicitly drawn rectangle).
        mask[max(0,y1-pad):min(height,y2+pad), max(0,x1-pad):min(width,x2+pad)] = 255
    return {
        "text": region.text, "texts": region.text.splitlines(),
        "translation": region.text, "translation_raw": region.text,
        "lines": [[[x1,y1],[x2,y1],[x2,y2],[x1,y2]] for x1,y1,x2,y2 in boxes],
        "center": [cx,cy], "angle": 0, "direction": "h",
        "language": "VIN", "target_lang": "VIN",
        "font_family": "Arial", "font_size": size, "font_color": fg,
        "bg_color": [0,0,0] if dark_bg else [255,255,255],
        "alignment": "center",
        "has_custom_white_frame": True,
        "white_frame_rect_local": [
            max(-cx,l-cx-margin), max(-cy,t-cy-margin),
            min(width-cx,r-cx+margin), min(height-cy,b-cy+margin),
        ],
    }


def write_google_edit_page(original: str, translated: str, stage: Path,
                           final: Path, page_name: str, regions: list[TextRegion],
                           *, reference_subdir: str = "") -> str:
    """Write one page into a private staging project, with its final JSON key."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    from manga_translator.utils.path_manager import get_json_path, get_inpainted_path

    if any(not r.text.strip() or not r.boxes for r in regions):
        raise ValueError("Ô chữ không hợp lệ.")
    if os.path.samefile(original, translated):
        raise ValueError("Hãy chọn ảnh gốc và ảnh dịch là hai file khác nhau.")
    if Path(page_name).name != page_name or not page_name.endswith(".png"):
        raise ValueError("Invalid project page name")
    with Image.open(translated) as im:
        rgb = np.array(ImageOps.exif_transpose(im).convert("RGB"), copy=True)
    with Image.open(original) as im:
        raw = ImageOps.exif_transpose(im)
        raw_width, raw_height = raw.size
    original_ratio = raw_width / raw_height
    translated_ratio = rgb.shape[1] / rgb.shape[0]
    if abs(translated_ratio / original_ratio - 1) > 0.08:
        raise ValueError(
            "Tỷ lệ ảnh gốc và ảnh dịch khác nhau quá nhiều. "
            "Hãy tải ảnh dịch trực tiếp từ Google, không dùng ảnh chụp màn hình web."
        )
    mask = np.zeros(rgb.shape[:2], dtype=np.uint8)
    payload = [_region_payload(region, rgb, mask) for region in regions]
    page = stage / page_name
    final_page = final / page_name
    if page.exists():
        raise FileExistsError(page)
    Image.fromarray(rgb).save(page, format="PNG")
    work = stage / "manga_translator_work"
    ref = work / "google_reference"
    if reference_subdir:
        ref = ref / reference_subdir
    ref.mkdir(parents=True, exist_ok=False)
    shutil.copy2(original, ref / ("original" + Path(original).suffix.lower()))
    shutil.copy2(translated, ref / ("google" + Path(translated).suffix.lower()))
    data = {
        "regions": payload,
        "original_width": int(rgb.shape[1]),
        "original_height": int(rgb.shape[0]),
        "render_text_source_version": 2,
        "skip_font_scaling": True,
        "skip_text_replacements": True,
    }
    if np.any(mask):
        clean = cv2.inpaint(rgb, mask, 3, cv2.INPAINT_TELEA)
        clean[mask == 0] = rgb[mask == 0]
        ok, encoded = cv2.imencode(".png", mask)
        if not ok:
            raise RuntimeError("Không tạo được mask.")
        Image.fromarray(clean).save(get_inpainted_path(str(page)))
        data["mask_raw"] = base64.b64encode(encoded.tobytes()).decode("ascii")
        data["mask_is_refined"] = True
    Path(get_json_path(str(page))).write_text(
        json.dumps({str(final_page): data}, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(final_page)


def create_google_edit_project(original: str, translated: str, destination: str,
                               regions: list[TextRegion]) -> tuple[str, str]:
    """Publish a new project atomically, never modify either input file."""
    if not regions:
        raise ValueError("Hãy chọn ít nhất một ô chữ có nội dung.")
    if not os.path.isdir(destination):
        raise ValueError("Thư mục lưu không tồn tại.")
    parent = Path(destination).resolve()
    stem = Path(original).stem
    name = f"GoogleEdit_{stem}"
    final = parent / name
    index = 2
    while final.exists():
        final = parent / f"{name}_{index}"
        index += 1
    stage = Path(tempfile.mkdtemp(prefix=".google-edit-", dir=parent))
    try:
        final_page = write_google_edit_page(
            original, translated, stage, final, stem + ".png", regions)
        os.rename(stage, final)
        return str(final), final_page
    finally:
        if stage.exists():
            shutil.rmtree(stage)
