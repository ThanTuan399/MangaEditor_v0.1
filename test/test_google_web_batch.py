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


def test_no_ocr_keeps_google_raster_and_marks_for_review(tmp_path):
    images,dest = _sources(tmp_path)
    result = run_google_batch(images[:1],dest,browser_factory=Browser,
                              ocr=lambda *_: [],tesseract="mock")
    assert result.completed == result.review_pages == 1
    page = Path(result.first_page)
    data = json.loads(Path(find_json_path(str(page))).read_text(encoding="utf-8"))[str(page)]
    assert data["regions"] == []
    assert "mask_raw" not in data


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
        dialog.consent.setChecked(True)
        assert dialog.run_button.isEnabled()
        dialog._set_images(images[:1])
        assert not dialog.run_button.isEnabled()
    finally:
        dialog.reject()
        app.processEvents()
