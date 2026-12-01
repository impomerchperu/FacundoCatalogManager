import time
from pathlib import Path
from threading import Event

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from models.product import Product


@pytest.mark.parametrize("format_name", ["excel", "csv", "pdf"])
def test_catalog_exports_keep_gui_responsive_and_report_completion(
    monkeypatch,
    tmp_path,
    format_name,
):
    from exporters.csv_exporter import CSVExporter
    from exporters.excel_exporter import ExcelExporter
    from exporters.pdf_exporter import PDFExporter
    from gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    extension = "xlsx" if format_name == "excel" else format_name
    output = tmp_path / f"catalogo.{extension}"
    started = Event()
    release = Event()
    gui_event = Event()
    messages = []

    def export(products, filename):
        assert [product.code for product in products] == ["FB-100"]
        started.set()
        assert release.wait(5)
        Path(filename).write_text("exported", encoding="utf-8")

    exporter = {
        "excel": ExcelExporter,
        "csv": CSVExporter,
        "pdf": PDFExporter,
    }[format_name]
    monkeypatch.setattr(exporter, "export", export)
    monkeypatch.setattr(
        QMessageBox,
        "information",
        lambda *args: messages.append(args[2]),
    )

    class Window(QMainWindow):
        _catalog_export_finished = MainWindow._catalog_export_finished
        _catalog_export_error = MainWindow._catalog_export_error
        _cleanup_catalog_export = MainWindow._cleanup_catalog_export

    window = Window()
    window.catalog_export_thread = None
    window.catalog_export_worker = None
    window.catalog_export_running = False

    MainWindow._start_catalog_export(
        window,
        format_name,
        [Product(code="FB-100", name="Producto")],
        str(output),
    )

    try:
        deadline = time.monotonic() + 5
        while not started.is_set() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert started.is_set()
        assert window.catalog_export_running

        QTimer.singleShot(0, gui_event.set)
        app.processEvents()
        assert gui_event.is_set()
        assert not output.exists()
    finally:
        release.set()

    deadline = time.monotonic() + 5
    while window.catalog_export_running and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)

    assert not window.catalog_export_running
    assert output.exists()
    assert any("Exportación exitosa" in message for message in messages)
    window.close()
