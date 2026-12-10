"""Optional browser-driven Google Images workflow; no private API or bypasses."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .google_image_import import (
    find_tesseract, parse_tesseract_tsv, write_google_edit_page,
)

GOOGLE_WEB_URL = "https://translate.google.com/?sl=auto&tl=vi&op=images&hl=en"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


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


class GoogleImageBrowser:
    """One visible Chromium session, one upload at a time, no account cookies."""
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
        response = page.goto(GOOGLE_WEB_URL, wait_until="domcontentloaded", timeout=30000)
        if response is not None and response.status >= 400:
            raise GoogleWebStopped(f"Google trả HTTP {response.status}; đã dừng.")
        _check_page(page)
        upload = page.locator('input[type="file"]')
        upload.first.wait_for(state="attached", timeout=20000)
        if upload.count() != 1:
            raise GoogleWebStopped("Không xác định được ô tải ảnh Google; giao diện có thể đã đổi.")
        upload.first.set_input_files(original, timeout=20000)
        # A fresh page navigation prevents reuse of the previous download button.
        pattern = re.compile(r"download\s+(?:the\s+)?(?:translated\s+image|translation)", re.I)
        button = page.get_by_role("button", name=pattern)
        # Poll a bounded amount of time so Stop and blocking pages are noticed.
        import time
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if cancelled():
                raise GoogleWebStopped("Đã dừng theo yêu cầu.")
            _check_page(page)
            if button.count() == 1 and button.first.is_visible() and button.first.is_enabled():
                break
            page.wait_for_timeout(500)
        else:
            raise GoogleWebStopped("Không tìm thấy nút tải bản dịch; Google có thể đã đổi giao diện.")
        with page.expect_download(timeout=20000) as info:
            button.first.click()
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
                     cancelled=lambda: False, browser_factory=GoogleImageBrowser,
                     ocr=local_ocr, tesseract=None, confidence=65):
    """Create one project with validated successful pages; stop on first error.

    Each page is written in its own temporary directory before merging. The
    final project is published even on interruption if prior pages succeeded.
    """
    from PIL import Image, ImageOps, ImageChops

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
                        progress(i-1, len(images), f"Đang OCR và tạo ô chữ {i}/{len(images)}")
                        candidates = ocr(translated, executable)
                        selected = [r for r in candidates if r.confidence >= confidence]
                        # Identical images may contain no translatable text or a
                        # failed result; keep as reference and flag for review.
                        with Image.open(original) as a, Image.open(translated) as b:
                            x = ImageOps.exif_transpose(a).convert("RGB")
                            y = ImageOps.exif_transpose(b).convert("RGB")
                            identical = x.size == y.size and ImageChops.difference(x,y).getbbox() is None
                        if identical:
                            selected = []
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
                            "review": identical or not selected or len(selected) < len(candidates),
                            "unselected_regions": [
                                {"text": r.text, "boxes": r.boxes, "confidence": r.confidence}
                                for r in candidates if r not in selected
                            ],
                            "identical_to_source": identical,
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
            "provider": "Google Translate Images (web)", "target": "vi",
            "completed": len(records), "total": len(images),
            "error": error, "pages": records,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        os.rename(stage, final)
        return BatchResult(str(final), str(final/records[0]["page"]), len(records), len(images),
                           sum(r["review"] for r in records), error)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
