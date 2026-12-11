"""Offline tests of automatic Google image queue; no real Google traffic."""
import _bootstrap  # noqa: F401

import json
from pathlib import Path

from PIL import Image, ImageDraw

from editor.google_image_import import TextRegion
from editor.google_web_batch import GoogleWebStopped, run_google_batch
from manga_translator.utils.path_manager import find_json_path


class Browser:
    def __init__(self, fail_at=None):
        self.calls = []
        self.fail_at = fail_at

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def translate(self, source, target, cancelled):
        self.calls.append(source)
        if len(self.calls) == self.fail_at:
            raise GoogleWebStopped("Google yêu cầu xác minh")
        target = target.with_suffix(".png")
        image = Image.new("RGB", (200, 160), "white")
        ImageDraw.Draw(image).rectangle((20,20,80,40), fill="black")
        image.save(target)
        return target


def _sources(tmp_path):
    folder = tmp_path / "chapter"
    folder.mkdir()
    paths = [folder/"001.png",folder/"002.png"]
    for path in paths:
        Image.new("RGB", (200,160), "gray").save(path)
    dest = tmp_path/"out"
    dest.mkdir()
    return paths, dest


def _ocr(*_):
    return [
        TextRegion("Chào bạn",((20,20,81,41),),98),
        TextRegion("Không chắc",((100,80,140,100),),25),
    ]


def test_batch_creates_one_editable_project_and_retains_google_results(tmp_path):
    images,dest = _sources(tmp_path)
    browser = Browser()
    progress = []
    result = run_google_batch(images,dest,browser_factory=lambda: browser,
                              ocr=_ocr,tesseract="mock",
                              progress=lambda *p: progress.append(p))
    assert result.completed == result.total == 2
    assert result.review_pages == 2
    assert result.error is None
    folder = Path(result.folder)
    assert len(list(folder.glob("*.png"))) == 2
    for page in folder.glob("*.png"):
        data = json.loads(Path(find_json_path(str(page))).read_text(encoding="utf-8"))
        region = data[str(page)]["regions"]
        assert len(region) == 1
        assert region[0]["translation"] == "Chào bạn"
        assert region[0]["font_family"] == "Arial"
    assert Path(result.first_page).exists()
    manifest = json.loads((folder/"manga_translator_work"/"google_auto_manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] == 2
    assert manifest["pages"][0]["unselected_regions"][0]["text"] == "Không chắc"
    assert len(list((folder/"manga_translator_work"/"google_reference").glob("*/google.png"))) == 2
    assert len(browser.calls) == 2
    assert progress[-1][:2] == (2,2)


def test_batch_stops_on_google_block_and_keeps_completed_pages(tmp_path):
    images,dest = _sources(tmp_path)
    browser = Browser(fail_at=2)
    result = run_google_batch(images,dest,browser_factory=lambda: browser,
                              ocr=_ocr,tesseract="mock")
    assert result.completed == 1
    assert result.total == 2
    assert "xác minh" in result.error
    assert len(list(Path(result.folder).glob("*.png"))) == 1
    assert len(list(dest.iterdir())) == 1


def test_failed_first_page_does_not_publish_empty_project(tmp_path):
    images,dest = _sources(tmp_path)
    result = run_google_batch(images,dest,browser_factory=lambda: Browser(fail_at=1),
                              ocr=_ocr,tesseract="mock")
    assert result.folder is None and result.completed == 0
    assert not list(dest.iterdir())


def test_no_ocr_does_not_publish_empty_editor_project(tmp_path):
    images,dest = _sources(tmp_path)
    result = run_google_batch(images[:1],dest,browser_factory=Browser,
                              ocr=lambda *_: [],tesseract="mock")
    assert result.completed == 0
    assert result.folder is None
    assert "OCR không tạo được ô chữ" in result.error
    assert not list(dest.iterdir())


def test_moderate_confidence_creates_regions_for_review(tmp_path):
    images,dest = _sources(tmp_path)
    result = run_google_batch(images[:1],dest,browser_factory=Browser,
                              ocr=lambda *_: [TextRegion("Chào bạn",((20,20,81,41),),53)],
                              tesseract="mock")
    assert result.completed == result.review_pages == 1
    page = Path(result.first_page)
    data = json.loads(Path(find_json_path(str(page))).read_text(encoding="utf-8"))[str(page)]
    assert data["regions"][0]["translation"] == "Chào bạn"
    assert data["mask_raw"]


def test_unchanged_image_is_not_published_even_if_ocr_has_text(tmp_path):
    import shutil
    images,dest = _sources(tmp_path)

    class Unchanged(Browser):
        def translate(self, source, target, cancelled):
            output = target.with_suffix(".png")
            shutil.copyfile(source, output)
            return output

    result = run_google_batch(images[:1],dest,browser_factory=Unchanged,
                              ocr=_ocr,tesseract="mock")
    assert result.completed == 0 and result.folder is None
    assert "giống ảnh gốc" in result.error
    assert not list(dest.iterdir())


def test_google_no_text_error_stops_even_if_download_available():
    from types import SimpleNamespace
    import pytest
    from editor import google_web_batch as mod

    page = SimpleNamespace(locator=lambda _: SimpleNamespace(
        inner_text=lambda **kw: "Download translation\nCan't detect text. This language may not be supported."
    ))
    with pytest.raises(GoogleWebStopped, match="không nhận diện"):
        mod._check_translation_status(page)


def test_translation_wait_rejects_persistent_error_before_click(monkeypatch):
    from types import SimpleNamespace
    import itertools
    import time
    import pytest
    from editor import google_web_batch as mod
    monkeypatch.setattr(mod, "_check_page", lambda _: None)
    clock = itertools.count()
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    page = SimpleNamespace(
        locator=lambda _: SimpleNamespace(inner_text=lambda **kw:
            "Download translation\nCan't detect text. This language may not be supported."),
        wait_for_timeout=lambda _: None,
    )
    button = SimpleNamespace(count=lambda: 1, first=SimpleNamespace(
        is_visible=lambda: True, is_enabled=lambda: True))
    with pytest.raises(GoogleWebStopped, match="không nhận diện"):
        mod._wait_for_translation(page, button, timeout=120, stable_seconds=3)


def test_translation_wait_tolerates_transient_error(monkeypatch):
    from types import SimpleNamespace
    import itertools
    import time
    from editor import google_web_batch as mod
    monkeypatch.setattr(mod, "_check_page", lambda _: None)
    clock = itertools.count()
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    statuses = itertools.chain(
        ["Can't detect text", "Translating..."], itertools.repeat("Download translation"))
    page = SimpleNamespace(
        locator=lambda _: SimpleNamespace(inner_text=lambda **kw: next(statuses)),
        wait_for_timeout=lambda _: None,
    )
    button = SimpleNamespace(count=lambda: 1, first=SimpleNamespace(
        is_visible=lambda: True, is_enabled=lambda: True))
    mod._wait_for_translation(page, button, timeout=120, stable_seconds=3)


def test_png_failure_retries_jpeg_once_and_keeps_diagnostic(tmp_path, monkeypatch):
    import pytest
    from types import SimpleNamespace
    from editor import google_web_batch as mod
    images, dest = _sources(tmp_path)
    browser = mod.GoogleImageBrowser("en", diagnostics_root=dest)
    browser.page = SimpleNamespace(screenshot=lambda **kw: None)
    monkeypatch.setattr(mod, "_check_page", lambda _: None)
    calls = []

    def fail(original, upload_path, target, cancelled):
        with Image.open(upload_path) as im:
            calls.append(im.format)
        raise mod.GoogleImageTextError("No text")

    monkeypatch.setattr(browser, "_translate_upload", fail)
    with pytest.raises(mod.GoogleWebStopped, match="PNG và JPEG"):
        browser.translate(str(images[0]), tmp_path/"result")
    assert calls == ["PNG", "JPEG"]
    folder = next(dest.glob("GoogleAuto_error_*"))
    assert (folder/"001.jpg").is_file()
    data = json.loads((folder/"diagnostic.json").read_text(encoding="utf-8"))
    assert data["source_language"] == "en"


def test_no_retry_on_service_block(tmp_path, monkeypatch):
    import pytest
    from editor import google_web_batch as mod
    images, dest = _sources(tmp_path)
    browser = mod.GoogleImageBrowser("en", diagnostics_root=dest)
    calls = []

    def blocked(*args):
        calls.append(1)
        raise mod.GoogleWebStopped("Google yêu cầu xác minh")

    monkeypatch.setattr(browser, "_translate_upload", blocked)
    with pytest.raises(mod.GoogleWebStopped, match="xác minh"):
        browser.translate(str(images[0]), tmp_path/"result")
    assert calls == [1]
    assert not list(dest.iterdir())


def test_near_identical_jpeg_reencoding_is_not_translation(tmp_path):
    from editor.google_web_batch import _same_image
    original = tmp_path/"source.png"
    compressed = tmp_path/"source.jpg"
    changed = tmp_path/"changed.png"
    image = Image.new("RGB",(600,800),"white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20,20,250,250),fill="black")
    draw.text((300,350),"English text",fill="black")
    image.save(original)
    image.save(compressed,quality=94)
    draw.rectangle((300,350,520,440),fill="black")
    image.save(changed)
    assert _same_image(original,compressed)
    assert not _same_image(original,changed)


def test_dialog_requires_consent_and_destination(tmp_path):
    from PyQt6.QtWidgets import QApplication
    from ui.main_page.pages.google_auto_dialog import GoogleAutoDialog
    app = QApplication.instance() or QApplication([])
    images,dest = _sources(tmp_path)
    dialog = GoogleAutoDialog(str(tmp_path))
    try:
        dialog._set_images(images)
        dialog.destination = str(dest)
        dialog._update()
        assert not dialog.run_button.isEnabled()
        assert dialog.source_language.currentData() == "en"
        dialog.consent.setChecked(True)
        assert dialog.run_button.isEnabled()
        dialog._set_images(images[:1])
        assert not dialog.run_button.isEnabled()
    finally:
        dialog.reject()
        app.processEvents()


def test_upload_prefers_public_browse_chooser_even_with_multiple_inputs(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from editor import google_web_batch as mod

    calls = []

    class Control:
        def is_visible(self):
            return True
        def click(self, **kwargs):
            calls.append("browse")

    class Items:
        def count(self):
            return 1
        def nth(self, index):
            return Control()

    chooser = SimpleNamespace(
        element=SimpleNamespace(get_attribute=lambda _: "image/*"),
        set_files=lambda source, **kw: calls.append(source),
    )
    page = SimpleNamespace(
        url=mod.GOOGLE_WEB_URL,
        get_by_role=lambda *a, **kw: Items(),
        get_by_text=lambda *a, **kw: Items(),
        expect_file_chooser=lambda **kw: nullcontext(SimpleNamespace(value=chooser)),
    )
    monkeypatch.setattr(mod, "_check_page", lambda _: None)
    mod._upload_image(page, "manga.webp")
    assert calls == ["browse", "manga.webp"]


def test_upload_fallback_chooses_only_image_input(monkeypatch):
    from types import SimpleNamespace
    from editor import google_web_batch as mod

    calls = []

    class Item:
        def __init__(self, accept):
            self.accept = accept
        def get_attribute(self, _):
            return self.accept
        def is_enabled(self):
            return True
        def set_input_files(self, source, **kwargs):
            calls.append((self.accept, source))

    class Items:
        def __init__(self, items):
            self.items = items
        def count(self):
            return len(self.items)
        def nth(self, index):
            return self.items[index]

    page = SimpleNamespace(
        url=mod.GOOGLE_WEB_URL,
        get_by_role=lambda *a, **kw: Items([]),
        get_by_text=lambda *a, **kw: Items([]),
        locator=lambda *a: Items([Item(".pdf,.docx"), Item("image/png,image/jpeg,image/webp")]),
    )
    monkeypatch.setattr(mod, "_check_page", lambda _: None)
    mod._upload_image(page, "manga.webp")
    assert calls == [("image/png,image/jpeg,image/webp", "manga.webp")]


def test_upload_stops_outside_image_mode(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from editor import google_web_batch as mod

    monkeypatch.setattr(mod, "_check_page", lambda _: None)
    page = SimpleNamespace(url="https://translate.google.com/?op=docs")
    with pytest.raises(mod.GoogleWebStopped, match="không ở chế độ"):
        mod._upload_image(page, "manga.webp")


def test_auto_project_loads_through_editor_file_service(tmp_path):
    """Use actual loader rather than merely asserting JSON file contents."""
    from types import SimpleNamespace
    import logging
    from services.file_service import FileService
    from editor.region_geometry_state import RegionGeometryState

    images,dest = _sources(tmp_path)
    result = run_google_batch(images[:1],dest,browser_factory=Browser,
                              ocr=_ocr,tesseract="mock")
    assert result.folder is not None
    service = FileService.__new__(FileService)
    service.logger = logging.getLogger(__name__)
    service.config_service = SimpleNamespace(get_config=lambda: None)
    regions, mask, size, overlays = service.load_translation_json(result.first_page)
    assert len(regions) == 1
    assert regions[0]["translation"] == "Chào bạn"
    assert regions[0]["translation_raw"] == "Chào bạn"
    assert size == (200,160)
    assert mask is not None and mask.any()
    geometry = RegionGeometryState.from_region_data(regions[0])
    assert geometry.has_custom_white_frame
    assert geometry.white_frame_local is not None


def test_google_auto_launches_installed_chrome():
    from unittest.mock import Mock
    from editor.google_web_batch import _launch_google_chrome
    playwright = Mock()
    browser = _launch_google_chrome(playwright)
    playwright.chromium.launch.assert_called_once_with(channel="chrome", headless=False)
    assert browser is playwright.chromium.launch.return_value


def test_google_auto_does_not_fallback_if_chrome_missing():
    from unittest.mock import Mock
    import pytest
    from editor.google_web_batch import _launch_google_chrome
    playwright = Mock()
    playwright.chromium.launch.side_effect = RuntimeError("Chrome not installed")
    with pytest.raises(GoogleWebStopped, match="Không mở được Google Chrome"):
        _launch_google_chrome(playwright)
    playwright.chromium.launch.assert_called_once_with(channel="chrome", headless=False)
