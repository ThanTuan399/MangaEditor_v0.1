"""Google image importer reconstructs native editable regions without altering input."""
import _bootstrap  # noqa: F401

import base64
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from editor.google_image_import import (
    TextRegion, create_google_edit_project, parse_tesseract_tsv,
)
from manga_translator.utils.path_manager import find_json_path, find_inpainted_path


TSV = """level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext
5\t1\t1\t1\t1\t1\t20\t20\t24\t12\t95\tXin
5\t1\t1\t1\t1\t2\t48\t20\t30\t12\t94\tchào
5\t1\t2\t1\t1\t1\t23\t35\t50\t13\t92\tbạn.
5\t1\t3\t1\t1\t1\t130\t24\t45\t12\t96\tKhác
5\t1\t3\t1\t2\t1\t130\t40\t45\t12\t10\tsai
"""


def _inputs(tmp_path):
    original = tmp_path / "raw.png"
    translated = tmp_path / "google.png"
    Image.new("RGB",(200,160),"gray").save(original)
    google = Image.new("RGB",(200,160),"white")
    draw = ImageDraw.Draw(google)
    draw.rectangle((20,20,90,50), fill="black")
    draw.rectangle((130,90,180,120), fill="black")
    google.save(translated)
    return original, translated


def test_tesseract_lines_merge_only_nearby_aligned_words():
    regions = parse_tesseract_tsv(TSV,200,160)
    assert len(regions) == 2
    assert regions[0].text == "Xin chào\nbạn."
    assert regions[0].bounds == (20,20,78,48)
    assert regions[1].text == "Khác"
    assert regions[1].bounds == (130,24,175,36)


def test_import_creates_json_and_clean_sidecar_only_for_selected_region(tmp_path):
    original,translated = _inputs(tmp_path)
    src_bytes, google_bytes = original.read_bytes(),translated.read_bytes()
    destination = tmp_path / "projects"
    destination.mkdir()
    folder,page = create_google_edit_project(
        str(original),str(translated),str(destination),
        [TextRegion("Xin chào bạn!",((20,20,91,51),),95)]
    )
    assert Path(page).parent == Path(folder)
    data = json.loads(Path(find_json_path(page)).read_text(encoding="utf-8"))[page]
    region = data["regions"][0]
    assert region["translation"] == "Xin chào bạn!"
    assert region["target_lang"] == "VIN"
    assert region["direction"] == "h"
    assert region["font_family"] == "Arial"
    assert region["has_custom_white_frame"]
    assert region["lines"] == [[[20,20],[91,20],[91,51],[20,51]]]
    mask = cv2.imdecode(np.frombuffer(base64.b64decode(data["mask_raw"]),np.uint8),cv2.IMREAD_GRAYSCALE)
    src = np.array(Image.open(translated).convert("RGB"))
    clean = np.array(Image.open(find_inpainted_path(page)).convert("RGB"))
    assert np.all(clean[mask == 0] == src[mask == 0])
    assert np.all(clean[100,150] == [0,0,0])
    assert np.all(clean[35,55] > 200)
    assert original.read_bytes() == src_bytes
    assert translated.read_bytes() == google_bytes
    work = Path(folder)/"manga_translator_work"/"google_reference"
    assert (work/"original.png").read_bytes() == src_bytes
    assert (work/"google.png").read_bytes() == google_bytes


def test_import_does_not_overwrite_prior_project(tmp_path):
    original,translated = _inputs(tmp_path)
    regions = [TextRegion("A",((20,20,91,51),))]
    a,_ = create_google_edit_project(str(original),str(translated),str(tmp_path),regions)
    b,_ = create_google_edit_project(str(original),str(translated),str(tmp_path),regions)
    assert a != b
    assert Path(a).is_dir() and Path(b).is_dir()


def test_import_refuses_empty_and_out_of_bounds_regions(tmp_path):
    original,translated = _inputs(tmp_path)
    dest = tmp_path / "projects"
    dest.mkdir()
    for regions in ([],[TextRegion("A",((300,300,330,330),))]):
        with pytest.raises(ValueError):
            create_google_edit_project(str(original),str(translated),str(dest),regions)
    assert not list(dest.iterdir())


def test_import_rolls_back_on_failure(tmp_path,monkeypatch):
    original,translated = _inputs(tmp_path)
    dest = tmp_path/"projects"
    dest.mkdir()
    def fail(*args,**kwargs):
        raise OSError("write failed")
    monkeypatch.setattr("editor.google_image_import.shutil.copy2",fail)
    with pytest.raises(OSError,match="write failed"):
        create_google_edit_project(str(original),str(translated),str(dest),
                                   [TextRegion("A",((20,20,91,51),))])
    assert not list(dest.iterdir())


def test_google_import_dialog_constructs_and_manual_region_can_be_checked(tmp_path):
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import Qt
    from ui.main_page.pages.google_image_import_dialog import GoogleImageImportDialog
    app = QApplication.instance() or QApplication([])
    original, translated = _inputs(tmp_path)
    dialog = GoogleImageImportDialog(str(tmp_path))
    try:
        dialog.original = str(original)
        dialog.translated = str(translated)
        dialog.preview.set_image(str(translated))
        region = TextRegion("Chào bạn", ((20,20,91,51),),95)
        dialog._set_regions([region])
        assert dialog.table.rowCount() == 1
        assert dialog.table.item(0,0).checkState() == Qt.CheckState.Unchecked
        dialog._select_all()
        assert dialog.table.item(0,0).checkState() == Qt.CheckState.Checked
        assert dialog.finish_button.isEnabled()
        dialog.table.selectRow(0)
        dialog._remove_region()
        assert dialog.table.rowCount() == 0
        assert not dialog.finish_button.isEnabled()
    finally:
        dialog.reject()
        dialog.dispose()
        app.processEvents()


def test_screenshot_aspect_ratio_rejected(tmp_path):
    original,translated = _inputs(tmp_path)
    Image.new("RGB",(400,160),"white").save(translated)
    with pytest.raises(ValueError,match="Tỷ lệ"):
        create_google_edit_project(str(original),str(translated),str(tmp_path),
                                   [TextRegion("A",((20,20,91,51),))])
