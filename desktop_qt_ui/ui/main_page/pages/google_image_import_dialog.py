"""User-mediated Google Images handoff, OCR review and native Editor import."""
from __future__ import annotations

import os
import tempfile

from PyQt6.QtCore import QProcess, QRectF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QGraphicsScene, QGraphicsView,
    QHeaderView, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
    QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from editor.google_image_import import (
    GOOGLE_IMAGES_URL, TextRegion, create_google_edit_project,
    find_tesseract, parse_tesseract_tsv,
)

IMAGE_FILTER = "Ảnh (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)"


class RegionPreview(QGraphicsView):
    """Draw a rectangle in the image's native pixel coordinates."""
    region_drawn = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.pixmap = None
        self._start = None
        self._drawing = None
        self._marks = []
        self.setMinimumWidth(300)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_image(self, path):
        self.scene().clear()
        self._marks = []
        self._start = self._drawing = None
        self.pixmap = QPixmap(path)
        if self.pixmap.isNull():
            raise ValueError("Không đọc được ảnh dịch.")
        self.scene().addPixmap(self.pixmap)
        self.scene().setSceneRect(QRectF(self.pixmap.rect()))
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.pixmap is not None and not self.pixmap.isNull():
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def set_regions(self, regions):
        for item in self._marks:
            self.scene().removeItem(item)
        self._marks = []
        for i, region in enumerate(regions):
            l,t,r,b = region.bounds
            pen = QPen(QColor("#12a3b4"), 2)
            pen.setCosmetic(True)
            self._marks.append(self.scene().addRect(l,t,r-l,b-t,pen))
            label = self.scene().addSimpleText(str(i+1))
            label.setBrush(QColor("#12a3b4"))
            label.setPos(l,t-17)
            self._marks.append(label)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.pixmap is not None:
            p = self.mapToScene(event.position().toPoint())
            if self.sceneRect().contains(p):
                self._start = p
                pen = QPen(QColor("#ff9900"), 2, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                self._drawing = self.scene().addRect(QRectF(p,p),pen)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._start is not None and self._drawing is not None:
            self._drawing.setRect(QRectF(self._start,
                self.mapToScene(event.position().toPoint())).normalized().intersected(self.sceneRect()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drawing is not None and self._start is not None:
            rect = QRectF(self._start, self.mapToScene(event.position().toPoint()))
            rect = rect.normalized().intersected(self.sceneRect())
            self.scene().removeItem(self._drawing)
            self._start = self._drawing = None
            if rect.width() >= 4 and rect.height() >= 4:
                self.region_drawn.emit(tuple(round(v) for v in
                    (rect.left(),rect.top(),rect.right(),rect.bottom())))
            return
        super().mouseReleaseEvent(event)


class GoogleImageImportDialog(QDialog):
    def __init__(self, start_dir="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Google Dịch ảnh → Editor")
        self.resize(1100, 760)
        self.start_dir = start_dir or os.getcwd()
        self.original = self.translated = self.ocr_image = ""
        self.result_project = None
        self.regions = []
        self._temp = tempfile.TemporaryDirectory(prefix="mangaeditor-google-")
        self._process = QProcess(self)
        self._process.finished.connect(self._ocr_finished)
        self._process.errorOccurred.connect(self._ocr_error)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._ocr_timeout)

        root = QVBoxLayout(self)
        instructions = QLabel(
            "1. Chọn ảnh gốc. 2. Mở Google Dịch, chọn ảnh đó, tải ảnh dịch về. "
            "3. Chọn file ảnh dịch (không dùng ảnh chụp trình duyệt). "
            "4. OCR hoặc kéo khung quanh từng câu cần sửa, kiểm tra rồi mở Editor.\n"
            "Chỉ vùng bạn tích chọn được dựng lại; phần còn lại giữ nguyên ảnh Google. "
            "Font và cỡ chữ được ước lượng, có thể chỉnh tiếp trong Editor."
        )
        instructions.setWordWrap(True)
        root.addWidget(instructions)

        row = QHBoxLayout()
        self.original_button = QPushButton("1. Chọn ảnh gốc")
        self.browser_button = QPushButton("2. Mở Google Dịch hình ảnh")
        self.copy_button = QPushButton("Sao chép đường dẫn ảnh gốc")
        self.translated_button = QPushButton("3. Chọn ảnh đã dịch")
        for button in (self.original_button,self.browser_button,self.copy_button,self.translated_button):
            row.addWidget(button)
        root.addLayout(row)
        self.original_label = QLabel("Ảnh gốc: chưa chọn")
        self.original_label.setWordWrap(True)
        self.translated_label = QLabel("Ảnh Google: chưa chọn")
        self.translated_label.setWordWrap(True)
        root.addWidget(self.original_label)
        root.addWidget(self.translated_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.preview = RegionPreview()
        splitter.addWidget(self.preview)
        self.table = QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels(["Dựng lại", "Nội dung (sửa được)", "OCR %"])
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0,75)
        self.table.setColumnWidth(2,65)
        self.table.setWordWrap(True)
        splitter.addWidget(self.table)
        splitter.setSizes([550,550])
        root.addWidget(splitter,1)

        controls = QHBoxLayout()
        self.ocr_button = QPushButton("Nhận dạng chữ Việt (Tesseract)")
        self.select_button = QPushButton("Chọn tất cả")
        self.remove_button = QPushButton("Xóa ô đang chọn khỏi danh sách")
        self.finish_button = QPushButton("Tạo dự án và mở Editor")
        self.cancel_button = QPushButton("Hủy")
        for button in (self.ocr_button,self.select_button,self.remove_button,self.finish_button,self.cancel_button):
            controls.addWidget(button)
        root.addLayout(controls)
        self.status = QLabel("Có thể khoanh từng câu trên ảnh và nhập nội dung bằng tay, không cần OCR.")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.original_button.clicked.connect(self._choose_original)
        self.browser_button.clicked.connect(self._open_browser)
        self.copy_button.clicked.connect(self._copy_original)
        self.translated_button.clicked.connect(self._choose_translated)
        self.ocr_button.clicked.connect(self._start_ocr)
        self.select_button.clicked.connect(self._select_all)
        self.remove_button.clicked.connect(self._remove_region)
        self.finish_button.clicked.connect(self._create_project)
        self.cancel_button.clicked.connect(self.reject)
        self.preview.region_drawn.connect(self._manual_region)
        self._update_buttons()

    def _update_buttons(self):
        running = self._process.state() != QProcess.ProcessState.NotRunning
        self.original_button.setEnabled(not running)
        self.browser_button.setEnabled(bool(self.original) and not running)
        self.copy_button.setEnabled(bool(self.original) and not running)
        self.translated_button.setEnabled(bool(self.original) and not running)
        self.ocr_button.setEnabled(bool(self.translated) and not running)
        self.select_button.setEnabled(bool(self.regions) and not running)
        self.remove_button.setEnabled(bool(self.regions) and not running)
        self.finish_button.setEnabled(bool(self.original and self.translated and self.regions) and not running)
        self.preview.setEnabled(not running)
        self.table.setEnabled(not running)

    def _choose_original(self):
        path,_ = QFileDialog.getOpenFileName(self,"Chọn ảnh truyện gốc",self.start_dir,IMAGE_FILTER)
        if path:
            if self.original and path != self.original:
                self.translated = self.ocr_image = ""
                self.translated_label.setText("Ảnh Google: chưa chọn")
                self.preview.scene().clear()
                self.preview.pixmap = None
                self.preview._marks = []
                self._set_regions([])
            self.original = path
            self.original_label.setText("Ảnh gốc: "+path)
            self._update_buttons()

    def _copy_original(self):
        if self.original:
            QApplication.clipboard().setText(self.original)

    def _open_browser(self):
        if not QDesktopServices.openUrl(QUrl(GOOGLE_IMAGES_URL)):
            QMessageBox.warning(self,"Google Dịch","Không mở được trình duyệt mặc định.")
            return
        self.status.setText("Trong Google Dịch: chọn ảnh gốc, đích Tiếng Việt, bấm tải bản dịch xuống. Sau đó chọn file vừa tải về ở bước 3.")

    def _choose_translated(self):
        path,_ = QFileDialog.getOpenFileName(self,"Chọn ảnh đã dịch tải từ Google",self.start_dir,IMAGE_FILTER)
        if not path:
            return
        try:
            if os.path.samefile(path,self.original):
                raise ValueError("Không chọn lại ảnh gốc ở bước này.")
            from PIL import Image, ImageOps
            with Image.open(path) as image:
                normal = ImageOps.exif_transpose(image).convert("RGB")
                temp = os.path.join(self._temp.name,"ocr.png")
                normal.save(temp)
            self.preview.set_image(temp)
            self.ocr_image = temp
            self.translated = path
            self.translated_label.setText("Ảnh Google: "+path)
            self._set_regions([])
            self.status.setText("Nhận dạng OCR hoặc kéo chuột quanh câu cần chỉnh sửa.")
        except Exception as exc:
            QMessageBox.warning(self,"Ảnh đã dịch",str(exc))
        self._update_buttons()

    def _set_regions(self, regions):
        self.regions = list(regions)
        self.table.setRowCount(0)
        for region in self.regions:
            self._append_row(region, checked=False)
        self.preview.set_regions(self.regions)
        self._update_buttons()

    def _append_row(self, region, *, checked):
        row = self.table.rowCount()
        self.table.insertRow(row)
        selected = QTableWidgetItem()
        selected.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        selected.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.table.setItem(row,0,selected)
        self.table.setItem(row,1,QTableWidgetItem(region.text))
        score = QTableWidgetItem(f"{region.confidence:.0f}" if region.confidence else "Tay")
        score.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        self.table.setItem(row,2,score)
        self.table.resizeRowToContents(row)

    def _select_all(self):
        for row in range(self.table.rowCount()):
            self.table.item(row,0).setCheckState(Qt.CheckState.Checked)

    def _remove_region(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.regions):
            self.regions.pop(row)
            self.table.removeRow(row)
            self.preview.set_regions(self.regions)
            self._update_buttons()

    def _manual_region(self, box):
        text, ok = QInputDialog.getMultiLineText(self,"Thêm ô chữ","Nhập câu tiếng Việt hiện có trong ô hoặc câu muốn thay:")
        if ok and text.strip():
            region = TextRegion(text.strip(),(box,))
            self.regions.append(region)
            self._append_row(region,checked=True)
            self.preview.set_regions(self.regions)
            self._update_buttons()

    def _start_ocr(self):
        executable = find_tesseract()
        if not executable:
            QMessageBox.information(self,"OCR tiếng Việt",
                "Chưa tìm thấy Tesseract OCR. Cài Tesseract với dữ liệu ngôn ngữ vie, "
                "hoặc kéo khung và nhập câu bằng tay. "
                "Có thể đặt biến MANGAEDITOR_TESSERACT trỏ đến tesseract.exe.")
            return
        if self.regions:
            if QMessageBox.question(self,"OCR lại","OCR lại sẽ thay danh sách ô hiện tại. Tiếp tục?") != QMessageBox.StandardButton.Yes:
                return
        self._process.setProgram(executable)
        self._process.setArguments([self.ocr_image,"stdout","-l","vie+eng","--psm","11","tsv"])
        self.status.setText("Đang OCR tiếng Việt trên máy (không gọi dịch vụ mạng)…")
        self._process.start()
        self._timer.start(120000)
        self._update_buttons()

    def _ocr_error(self, _error):
        self._timer.stop()
        self.status.setText("Không chạy được OCR: "+self._process.errorString())
        self._update_buttons()

    def _ocr_timeout(self):
        self._process.kill()
        self.status.setText("OCR quá thời gian; có thể khoanh vùng chữ bằng tay.")

    def _ocr_finished(self, code, _status):
        self._timer.stop()
        output = bytes(self._process.readAllStandardOutput()).decode("utf-8","replace")
        error = bytes(self._process.readAllStandardError()).decode("utf-8","replace")
        if code != 0:
            self.status.setText("OCR thất bại. Kiểm tra đã cài vie.traineddata và eng.traineddata; hoặc khoanh tay.")
            if error:
                QMessageBox.warning(self,"OCR tiếng Việt",error[-1800:])
        else:
            regions = parse_tesseract_tsv(output,self.preview.pixmap.width(),self.preview.pixmap.height())
            self._set_regions(regions)
            self.status.setText(f"Tìm thấy {len(regions)} ô. Kiểm tra nội dung/vị trí, tích ô cần dựng lại; kéo thêm khung nếu thiếu.")
        self._update_buttons()

    def _create_project(self):
        self.table.clearFocus()
        selected = []
        for row,region in enumerate(self.regions):
            if self.table.item(row,0).checkState() == Qt.CheckState.Checked:
                text = self.table.item(row,1).text().strip()
                if not text:
                    QMessageBox.warning(self,"Google Dịch","Ô đã chọn chưa có nội dung.")
                    return
                selected.append(TextRegion(text,region.boxes,region.confidence))
        if not selected:
            QMessageBox.information(self,"Google Dịch","Tích chọn ít nhất một ô chữ để dựng lại.")
            return
        folder = QFileDialog.getExistingDirectory(self,"Chọn nơi lưu dự án GoogleEdit",self.start_dir)
        if not folder:
            return
        self.finish_button.setEnabled(False)
        try:
            self.result_project = create_google_edit_project(self.original,self.translated,folder,selected)
        except Exception as exc:
            QMessageBox.critical(self,"Không tạo được dự án",str(exc))
            self._update_buttons()
            return
        self.accept()

    def reject(self):
        self._timer.stop()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(1000)
        super().reject()

    def dispose(self):
        self._temp.cleanup()
