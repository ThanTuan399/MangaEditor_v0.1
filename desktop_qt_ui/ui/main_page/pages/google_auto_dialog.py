"""Automatic Google Images chapter queue, with explicit upload consent."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout,
)
from editor.google_web_batch import IMAGE_SUFFIXES, SOURCE_LANGUAGES, run_google_batch
from editor.google_image_import import find_tesseract


class GoogleBatchThread(QThread):
    progress_changed = pyqtSignal(int, int, str)
    result_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, images, destination, parent=None, *, source_language="en"):
        super().__init__(parent)
        self.images, self.destination = tuple(images), destination
        self.source_language = source_language

    def run(self):
        try:
            result = run_google_batch(
                self.images, self.destination, progress=self.progress_changed.emit,
                cancelled=self.isInterruptionRequested,
                source_language=self.source_language,
            )
            self.result_ready.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class GoogleAutoDialog(QDialog):
    def __init__(self, start_dir="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Google Dịch ảnh tự động → Editor")
        self.resize(760, 540)
        self.start_dir = start_dir or os.getcwd()
        self.images = []
        self.destination = ""
        self.result_project = None
        self.worker = None
        self._result = None
        self._error = None
        root = QVBoxLayout(self)
        info = QLabel(
            "Chọn ảnh hoặc thư mục chương → bắt đầu. App mở Google Chrome, tự tải từng ảnh "
            "lên Google Dịch hình ảnh, tải ảnh dịch về, OCR tiếng Việt và tạo dự án Editor. "
            "Một lượt xử lý tuần tự; dừng khi Google báo lỗi hoặc yêu cầu xác minh. "
            "Không cần thao tác tải xuống bằng tay. Font của vùng OCR là ước lượng."
        )
        info.setWordWrap(True)
        root.addWidget(info)
        row = QHBoxLayout()
        self.files_button = QPushButton("Chọn ảnh")
        self.folder_button = QPushButton("Chọn thư mục chương")
        self.destination_button = QPushButton("Chọn nơi lưu dự án")
        for button in (self.files_button,self.folder_button,self.destination_button):
            row.addWidget(button)
        root.addLayout(row)
        language_row = QHBoxLayout()
        language_row.addWidget(QLabel("Ngôn ngữ chữ trên ảnh:"))
        self.source_language = QComboBox()
        for code, label in SOURCE_LANGUAGES.items():
            self.source_language.addItem(label, code)
        self.source_language.setCurrentIndex(self.source_language.findData("en"))
        language_row.addWidget(self.source_language)
        language_row.addWidget(QLabel("→ Tiếng Việt"))
        language_row.addStretch()
        root.addLayout(language_row)
        self.files = QListWidget()
        root.addWidget(self.files, 1)
        self.output_label = QLabel("Nơi lưu: chưa chọn")
        self.output_label.setWordWrap(True)
        root.addWidget(self.output_label)
        self.consent = QCheckBox(
            "Tôi có quyền sử dụng các ảnh đã chọn và đồng ý gửi chúng đến Google Dịch."
        )
        root.addWidget(self.consent)
        self.progress = QProgressBar()
        root.addWidget(self.progress)
        self.status = QLabel("Cần Google Chrome, Playwright và Tesseract vie+eng (xem tài liệu dự án).")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        actions = QHBoxLayout()
        self.run_button = QPushButton("Dịch tự động và mở Editor")
        self.stop_button = QPushButton("Dừng")
        self.close_button = QPushButton("Đóng")
        for button in (self.run_button,self.stop_button,self.close_button):
            actions.addWidget(button)
        root.addLayout(actions)
        self.files_button.clicked.connect(self._choose_files)
        self.folder_button.clicked.connect(self._choose_folder)
        self.destination_button.clicked.connect(self._choose_destination)
        self.consent.toggled.connect(self._update)
        self.run_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self._stop)
        self.close_button.clicked.connect(self.reject)
        self._update()

    def _running(self):
        return self.worker is not None and self.worker.isRunning()

    def _update(self, *_):
        busy = self._running()
        for button in (self.files_button,self.folder_button,self.destination_button,self.consent,self.source_language):
            button.setEnabled(not busy)
        self.run_button.setEnabled(not busy and bool(self.images and self.destination) and self.consent.isChecked())
        self.stop_button.setEnabled(busy)
        self.close_button.setEnabled(not busy)

    @staticmethod
    def _natural_key(path):
        import re
        return [(0,int(x)) if x.isdigit() else (1,x.casefold())
                for x in re.split(r"(\d+)", str(path))]

    def _set_images(self, paths):
        self.images = sorted(set(map(str,paths)), key=self._natural_key)
        self.files.clear()
        self.files.addItems(self.images)
        self.consent.setChecked(False)
        self.progress.setRange(0,max(1,len(self.images)))
        self.progress.setValue(0)
        self.status.setText(f"Đã chọn {len(self.images)} ảnh.")
        self._update()

    def _choose_files(self):
        paths,_ = QFileDialog.getOpenFileNames(self,"Chọn ảnh truyện",self.start_dir,
                                             "Ảnh (*.png *.jpg *.jpeg *.webp)")
        if paths:
            self._set_images(paths)

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self,"Chọn thư mục chứa ảnh truyện",self.start_dir)
        if folder:
            # One chapter folder; no recursion into output or work folders.
            self._set_images(p for p in Path(folder).iterdir()
                             if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)

    def _choose_destination(self):
        folder = QFileDialog.getExistingDirectory(self,"Chọn nơi lưu dự án GoogleAuto",self.start_dir)
        if folder:
            self.destination = folder
            self.output_label.setText("Nơi lưu: " + folder)
            self._update()

    def _start(self):
        if self._running() or not self.images or not self.destination or not self.consent.isChecked():
            return
        if importlib.util.find_spec("playwright") is None or not find_tesseract():
            QMessageBox.warning(self,"Thiếu công cụ",
                "Cài Google Chrome, Playwright và Tesseract OCR (vie+eng) theo doc/GOOGLE_IMAGE_EDIT_VI.md trước khi chạy.")
            return
        self._result = self._error = None
        self.worker = GoogleBatchThread(
            self.images, self.destination, self,
            source_language=self.source_language.currentData(),
        )
        self.worker.progress_changed.connect(self._on_progress)
        self.worker.result_ready.connect(self._on_result)
        self.worker.failed.connect(self._on_error)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self._update()

    def _on_progress(self, done, total, message):
        self.progress.setRange(0,total)
        self.progress.setValue(done)
        self.status.setText(message)

    def _stop(self):
        if self._running():
            self.worker.requestInterruption()
            self.stop_button.setEnabled(False)
            self.status.setText("Đang dừng ở điểm an toàn; ảnh đã hoàn thành sẽ được giữ lại.")

    def _on_result(self, result):
        self._result = result

    def _on_error(self, message):
        self._error = message

    def _finished(self):
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.deleteLater()
        self._update()
        result = self._result
        if self._error or result is None or not result.folder:
            message = self._error or (result.error if result else "Không có kết quả.")
            self.status.setText(message or "Không có kết quả.")
            QMessageBox.warning(self,"Google Auto",self.status.text())
            return
        self.result_project = (result.folder,result.first_page)
        msg = f"Đã tạo dự án: {result.completed}/{result.total} trang; {result.review_pages} trang cần rà soát."
        if result.error:
            msg += "\nĐã dừng: " + result.error + "\nCác trang hoàn thành đã được giữ lại."
        QMessageBox.information(self,"Google Auto",msg)
        self.accept()

    def reject(self):
        if self._running():
            self._stop()
            return
        super().reject()

    def closeEvent(self,event):
        if self._running():
            self._stop()
            event.ignore()
        else:
            super().closeEvent(event)
