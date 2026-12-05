"""Export a catalog file without blocking the main Qt event loop."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal, Slot

if TYPE_CHECKING:
    from models.product import Product


class CatalogExportWorker(QObject):
    finished = Signal(str, str)
    error = Signal(str, str)

    def __init__(
        self,
        format_name: str,
        products: list[Product],
        filename: str,
    ) -> None:
        super().__init__()
        if format_name not in {"excel", "csv", "pdf"}:
            raise ValueError("Formato de exportación no válido.")
        self._format_name = format_name
        self._products = products
        self._filename = filename

    @Slot()
    def run(self) -> None:
        try:
            if self._format_name == "excel":
                from exporters.excel_exporter import ExcelExporter

                ExcelExporter.export(self._products, self._filename)
            elif self._format_name == "csv":
                from exporters.csv_exporter import CSVExporter

                CSVExporter.export(self._products, self._filename)
            else:
                from exporters.pdf_exporter import PDFExporter

                PDFExporter.export(self._products, self._filename)
        except Exception as error:  # noqa: BLE001
            self.error.emit(self._format_name, str(error))
        else:
            self.finished.emit(self._format_name, self._filename)
