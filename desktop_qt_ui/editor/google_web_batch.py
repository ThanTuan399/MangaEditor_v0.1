"""Optional browser-driven Google Images workflow; no private API or bypasses."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from .google_image_import import (
    find_tesseract, parse_tesseract_tsv, write_google_edit_page,
)

GOOGLE_WEB_URL = "https://translate.google.com/?sl=auto&tl=vi&op=images&hl=en"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
SOURCE_LANGUAGES = {"en": "Tiếng Anh", "ja": "Tiếng Nhật", "zh-CN": "Tiếng Trung (giản thể)", "zh-TW": "Tiếng Trung (phồn thể)", "ko": "Tiếng Hàn", "auto": "Tự phát hiện"}


class GoogleWebStopped(RuntimeError):
    """No further requests should be made for this batch."""


@dataclass(frozen=True)
class BatchResult:
    folder: str | None
    first_page: str | None
    completed: int
    total: int
    review_pages: int
    error: str | None


def _check_page(page):
    parsed = urlparse(page.url)
    if parsed.hostname != "translate.google.com":
        raise GoogleWebStopped(
            "Google chuyển sang trang đăng nhập, xác minh hoặc đồng ý điều khoản. "
            "Dừng tự động; không vượt qua kiểm tra của Google.")
    body = page.locator("body").inner_text(timeout=5000).lower()
    if any(x in body for x in (
        "unusual traffic", "too many requests", "verify you are human",
        "our systems have detected", "captcha", "try again later",
        "before you continue to google",
    )):
        raise GoogleWebStopped("Google yêu cầu xác minh hoặc giới hạn truy cập; đã dừng.")


def _check_translation_status(page):
    """Google may enable Download even when its OCR reports failure."""
    body = page.locator("body").inner_text(timeout=5000).casefold().replace("’", "'")
    errors = (
        "can't detect text", "cannot detect text", "couldn't detect text",
        "this language may not be supported", "no text detected",
        "couldn't translate", "can't translate this image",
        "translation failed", "không thể phát hiện văn bản",
        "không thể nhận dạng văn bản", "không tìm thấy văn bản",
        "không thể dịch hình ảnh",
    )
    if any(message in body for message in errors):
        raise GoogleWebStopped(
            "Google không nhận diện/dịch được chữ trong ảnh. "
            "Hãy chọn đúng ngôn ngữ nguồn (ví dụ Tiếng Anh thay vì Tự phát hiện). "
            "Không lưu ảnh gốc thành bản dịch."
        )
    return "translating" in body or "đang dịch" in body


def _wait_for_translation(page, button, cancelled=lambda: False, *, timeout=120, stable_seconds=3):
    """Require a continuously ready download control, no loading/error message."""
    import time
    deadline = time.monotonic() + timeout
    ready_since = None
    while time.monotonic() < deadline:
        if cancelled():
            raise GoogleWebStopped("Đã dừng theo yêu cầu.")
        _check_page(page)
        loading = _check_translation_status(page)
        ready = (not loading and button.count() == 1
                 and button.first.is_visible() and button.first.is_enabled())
        if ready:
            now = time.monotonic()
            if ready_since is None:
                ready_since = now
            if now - ready_since >= stable_seconds:
                return
        else:
            ready_since = None
        page.wait_for_timeout(250)
    raise GoogleWebStopped("Google chưa hoàn thành bản dịch hợp lệ trong thời gian chờ.")


def _same_image(original, translated):
    """Reject identical / almost identical raster even after JPEG recompression."""
    import numpy as np
    from PIL import Image, ImageOps
    with Image.open(original) as a, Image.open(translated) as b:
        x = ImageOps.exif_transpose(a).convert("RGB")
        y = ImageOps.exif_transpose(b).convert("RGB")
        if abs((x.width/x.height)/(y.width/y.height) - 1) > 0.02:
            return False
        size = (min(x.width, 1200), max(1, round(x.height * min(x.width, 1200)/x.width)))
        if size[1] > 2400:
            size = (max(1, round(size[0]*2400/size[1])), 2400)
        x = np.asarray(x.resize(size, Image.Resampling.BILINEAR), dtype=np.int16)
        y = np.asarray(y.resize(size, Image.Resampling.BILINEAR), dtype=np.int16)
        delta = np.max(np.abs(x-y), axis=2)
        # Conservative: allow minor compression noise, but avoid rejecting
        # small actual text changes. Unchanged/ambiguous pages need review.
        return bool(np.mean(delta) < 2.0 and np.mean(delta > 32) < 0.0005)


def _upload_image(page, original, cancelled=lambda: False):
    """Prefer Google's public Browse control; never choose an ambiguous input."""
    import re
    import time

    browse_name = re.compile(
        r"^(?:browse your (?:computer|files)|browse files|chọn tệp|"
        r"duyệt (?:qua )?(?:máy tính|tệp)(?: của bạn)?)$", re.I
    )
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if cancelled():
            raise GoogleWebStopped("Đã dừng theo yêu cầu.")
        _check_page(page)
        if parse_qs(urlparse(page.url).query).get("op") != ["images"]:
            raise GoogleWebStopped("Google không ở chế độ dịch hình ảnh; đã dừng.")
        # Google's help documents this control. A click yields the correct
        # file chooser even when several hidden file inputs coexist.
        for controls in (page.get_by_role("button", name=browse_name),
                         page.get_by_text(browse_name, exact=True)):
            visible = [controls.nth(i) for i in range(controls.count())
                       if controls.nth(i).is_visible()]
            if len(visible) == 1:
                with page.expect_file_chooser(timeout=10000) as info:
                    visible[0].click(timeout=10000)
                chooser = info.value
                accept = (chooser.element.get_attribute("accept") or "").lower()
                if accept and not _accepts_images(accept):
                    raise GoogleWebStopped("Nút chọn tệp không nhận ảnh; đã dừng.")
                chooser.set_files(original, timeout=20000)
                return
        # Fallback to a uniquely identifiable, enabled image input only.
        inputs = page.locator('input[type="file"]')
        eligible = []
        for i in range(inputs.count()):
            item = inputs.nth(i)
            accept = (item.get_attribute("accept") or "").lower()
            if item.is_enabled() and _accepts_images(accept):
                eligible.append(item)
        if len(eligible) == 1:
            eligible[0].set_input_files(original, timeout=20000)
            return
        page.wait_for_timeout(500)
    # Include counts/types, never cookies, tokens, or full DOM.
    inputs = page.locator('input[type="file"]')
    accepts = [(inputs.nth(i).get_attribute("accept") or "(trống)")
               for i in range(min(inputs.count(), 10))]
    raise GoogleWebStopped(
        f"Không xác định được ô tải ảnh Google ({inputs.count()} ô file; "
        f"accept: {', '.join(accepts)}). Hãy kiểm tra tab Hình ảnh."
    )


def _accepts_images(accept):
    return any(part.strip().startswith("image/") or
               part.strip() in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
               for part in accept.lower().split(","))


class GoogleImageBrowser:
    """One visible Chromium session, one upload at a time, no account cookies."""
    def __init__(self, source_language="en"):
        if source_language not in SOURCE_LANGUAGES:
            raise ValueError("Ngôn ngữ nguồn không được hỗ trợ.")
        self.source_language = source_language

    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError("Thiếu Playwright. Xem hướng dẫn cài Google Auto.") from exc
        self.playwright = sync_playwright().start()
        try:
            self.browser = self.playwright.chromium.launch(headless=False)
            self.context = self.browser.new_context(
                locale="en-US", accept_downloads=True,
            )
            self.page = self.context.new_page()
            self.page.set_default_timeout(15000)
            return self
        except Exception:
            self.playwright.stop()
            raise

    def __exit__(self, *_):
        try:
            self.browser.close()
        finally:
            self.playwright.stop()

    def translate(self, original: str, target: Path, cancelled=lambda: False):
        """Upload using public file input, download using public download button."""
        from PIL import Image
        import re

        if cancelled():
            raise GoogleWebStopped("Đã dừng theo yêu cầu.")
        page = self.page
        url = GOOGLE_WEB_URL.replace("sl=auto", f"sl={self.source_language}")
        response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if response is not None and response.status >= 400:
            raise GoogleWebStopped(f"Google trả HTTP {response.status}; đã dừng.")
        _check_page(page)
        # Use PNG to avoid WebP format/EXIF ambiguity in the image uploader.
        from PIL import ImageOps
        with tempfile.TemporaryDirectory(prefix="google-upload-") as temp:
            upload_path = Path(temp) / "page.png"
            with Image.open(original) as im:
                ImageOps.exif_transpose(im).convert("RGB").save(upload_path)
            _upload_image(page, str(upload_path), cancelled)
            pattern = re.compile(r"download\s+(?:the\s+)?(?:translated\s+image|translation)", re.I)
            button = page.get_by_role("button", name=pattern)
            _wait_for_translation(page, button, cancelled)
            _check_page(page)
            _check_translation_status(page)
            with page.expect_download(timeout=20000) as info:
                button.first.click()
            # Catch an error toast that appeared while the download was triggered.
            _check_translation_status(page)
        downloaded = info.value
        if downloaded.failure():
            raise GoogleWebStopped("Tải ảnh dịch thất bại.")
        suffix = Path(downloaded.suggested_filename).suffix.lower()
        if suffix not in IMAGE_SUFFIXES:
            raise GoogleWebStopped("Google không trả về định dạng ảnh dự kiến.")
        target = target.with_suffix(suffix)
        downloaded.save_as(str(target))
        with Image.open(target) as im:
            if im.format not in {"PNG", "JPEG", "WEBP"}:
                raise GoogleWebStopped("File tải xuống không phải ảnh hợp lệ.")
            im.verify()
        if _same_image(original, target):
            raise GoogleWebStopped("Ảnh Google trả về gần như giống ảnh gốc; chưa xác nhận được bản dịch.")
        return target


def local_ocr(image: Path, executable: str):
    """OCR Google raster locally; no additional network calls."""
    from PIL import Image, ImageOps
    with tempfile.TemporaryDirectory(prefix="google-ocr-") as tmp:
        path = Path(tmp) / "ocr.png"
        with Image.open(image) as im:
            rgb = ImageOps.exif_transpose(im).convert("RGB")
            width, height = rgb.size
            rgb.save(path)
        result = subprocess.run(
            [executable, str(path), "stdout", "-l", "vie+eng", "--psm", "11", "tsv"],
            capture_output=True, timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise RuntimeError("OCR tiếng Việt thất bại: " + result.stderr.decode("utf-8", "replace")[-1000:])
        return parse_tesseract_tsv(result.stdout.decode("utf-8", "replace"), width, height)


def run_google_batch(images, destination, *, progress=lambda *_: None,
                     cancelled=lambda: False, browser_factory=None,
                     ocr=local_ocr, tesseract=None, confidence=65, source_language="en"):
    """Create one project with validated successful pages; stop on first error.

    Each page is written in its own temporary directory before merging. The
    final project is published even on interruption if prior pages succeeded.
    """
    if source_language not in SOURCE_LANGUAGES:
        raise ValueError("Ngôn ngữ nguồn không được hỗ trợ.")
    if browser_factory is None:
        browser_factory = lambda: GoogleImageBrowser(source_language)

    images = [str(Path(p).resolve()) for p in images]
    if not images or len(set(images)) != len(images):
        raise ValueError("Danh sách ảnh rỗng hoặc trùng.")
    if any(not Path(p).is_file() or Path(p).suffix.lower() not in IMAGE_SUFFIXES for p in images):
        raise ValueError("Chỉ hỗ trợ file PNG, JPEG, WebP.")
    executable = tesseract or find_tesseract()
    if not executable:
        raise RuntimeError("Cần Tesseract OCR với vie và eng trước khi chạy tự động.")
    # Fail before any upload if OCR installation is incomplete.
    if tesseract is None:
        check = subprocess.run([executable, "--list-langs"], capture_output=True, timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        langs = set(check.stdout.decode("utf-8", "replace").splitlines())
        if check.returncode or not {"vie", "eng"} <= langs:
            raise RuntimeError("Tesseract chưa có dữ liệu vie và eng.")
    parent = Path(destination).resolve()
    if not parent.is_dir():
        raise ValueError("Thư mục đích không tồn tại.")
    name = "GoogleAuto_" + Path(images[0]).parent.name
    final = parent / name
    index = 2
    while final.exists():
        final = parent / f"{name}_{index}"
        index += 1
    stage = Path(tempfile.mkdtemp(prefix=".google-auto-", dir=parent))
    records = []
    error = None
    try:
        with tempfile.TemporaryDirectory(prefix="google-auto-download-") as downloads:
            try:
                with browser_factory() as browser:
                    for i, original in enumerate(images, 1):
                        if cancelled():
                            raise GoogleWebStopped("Đã dừng theo yêu cầu.")
                        progress(i-1, len(images), f"Google đang dịch {i}/{len(images)}: {Path(original).name}")
                        translated = Path(browser.translate(original, Path(downloads)/str(i), cancelled))
                        if cancelled():
                            raise GoogleWebStopped("Đã dừng theo yêu cầu.")
                        if _same_image(original, translated):
                            raise GoogleWebStopped(
                                f"{Path(original).name}: ảnh Google gần như giống ảnh gốc; "
                                "không lưu thành bản dịch. Kiểm tra ngôn ngữ nguồn."
                            )
                        progress(i-1, len(images), f"Đang OCR và tạo ô chữ {i}/{len(images)}")
                        candidates = ocr(translated, executable)
                        selected = [r for r in candidates if r.confidence >= confidence]
                        # If nothing meets the conservative threshold, admit
                        # moderately confident candidates for manual review.
                        needs_review = not selected
                        if not selected:
                            selected = [r for r in candidates if r.confidence >= 40]
                        if not selected:
                            raise GoogleWebStopped(
                                f"{Path(original).name}: đã nhận ảnh nhưng OCR không tạo được ô chữ. "
                                "Không mở trang rỗng trong Editor."
                            )
                        page_name = f"{i:04d}_{Path(original).stem}.png"
                        with tempfile.TemporaryDirectory(prefix=".page-", dir=stage) as one:
                            one = Path(one)
                            final_page = write_google_edit_page(
                                original, str(translated), one, final, page_name,
                                selected, reference_subdir=Path(page_name).stem,
                            )
                            # Merge only fully written pages; unique indexed names
                            # avoid JSON or image collisions, even equal source names.
                            shutil.copytree(one, stage, dirs_exist_ok=True)
                        records.append({
                            "source": original, "page": page_name,
                            "editable_regions": len(selected),
                            "review": needs_review or len(selected) < len(candidates),
                            "unselected_regions": [
                                {"text": r.text, "boxes": r.boxes, "confidence": r.confidence}
                                for r in candidates if r not in selected
                            ],
                            "identical_to_source": False,
                        })
                        progress(i, len(images), f"Đã xử lý {i}/{len(images)}")
            except Exception as exc:
                error = str(exc)
        if not records:
            return BatchResult(None, None, 0, len(images), 0, error or "Không có ảnh kết quả.")
        # Delete any incomplete page artifacts left by a failed merge.
        valid = {Path(r["page"]).stem for r in records}
        work = stage / "manga_translator_work"
        for p in stage.glob("*.png"):
            if p.stem not in valid:
                p.unlink()
        # The staging project is private until this atomic rename.
        (work/"google_auto_manifest.json").write_text(json.dumps({
            "provider": "Google Translate Images (web)", "target": "vi", "source_language": source_language,
            "completed": len(records), "total": len(images),
            "error": error, "pages": records,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        os.rename(stage, final)
        return BatchResult(str(final), str(final/records[0]["page"]), len(records), len(images),
                           sum(r["review"] for r in records), error)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
