from __future__ import annotations

import re
from collections.abc import Iterable
from colorsys import hsv_to_rgb
from functools import lru_cache
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, ClassVar

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU
from openpyxl.worksheet.worksheet import Worksheet
from PIL import Image, ImageColor, ImageFont

from config.runtime_paths import resolve_data_path
from exporters.catalog_export_schema import export_rows
from exporters.xlsx_rich_text_compat import save_with_shared_rich_text
from models.scraping.detail_description_policy import (
    detail_html_bold_ranges,
    detail_html_matches_text,
    has_redundant_product_color_detail,
)
from scrapers.extractors.product_image_extractor import ProductImageExtractor
from services.stock_color_palette import known_stock_color_style


class ExcelExporter:
    """Exporta un catálogo XLSX sencillo, editable y sin automatización externa."""

    EXCEL_HEADERS: ClassVar[tuple[str, ...]] = (
        "Imagen",
        "Código",
        "Producto",
        "Detalle",
        "Categoría",
        "Color",
        "Stock",
        "Precio muestra",
        "Precio ciento",
        "Precio millar",
    )

    LEFT_INDENT_HEADERS: ClassVar[frozenset[str]] = frozenset(
        {"Producto", "Detalle", "Categoría", "Color"}
    )
    RIGHT_INDENT_HEADERS: ClassVar[frozenset[str]] = frozenset({"Stock"})
    PRICE_HEADERS: ClassVar[frozenset[str]] = frozenset(
        {"Precio muestra", "Precio ciento", "Precio millar"}
    )
    BOLD_DATA_HEADERS: ClassVar[frozenset[str]] = frozenset(
        {
            "Código",
            "Producto",
            "Stock",
            *PRICE_HEADERS,
        }
    )
    HEADER_WRAP_HEADERS: ClassVar[frozenset[str]] = PRICE_HEADERS
    INDENT_LEVEL: ClassVar[int] = 1
    COLOR_INDENT_LEVEL: ClassVar[int] = 1
    BODY_FONT_NAME: ClassVar[str] = "Calibri"
    BODY_FONT_SIZE: ClassVar[float] = 11.0
    BODY_TEXT_COLOR: ClassVar[str] = "FF173F6D"
    HEADER_TEXT_COLOR: ClassVar[str] = "FFFFFFFF"
    HEADER_FILL_COLOR: ClassVar[str] = "FF00B0F0"
    HEADER_BORDER_COLOR: ClassVar[str] = "FFFFFFFF"

    COLUMN_WIDTHS: ClassVar[dict[str, float]] = {
        "Imagen": 20.0,
        "Código": 18.33203125,
        "Producto": 28.77734375,
        "Detalle": 57.21875,
        "Categoría": 26.0,
        "Color": 22.21875,
        "Stock": 9.6640625,
        "Precio muestra": 17.109375,
        "Precio ciento": 15.0,
        "Precio millar": 14.44140625,
    }

    LOCAL_CURRENCY_FORMAT: ClassVar[str] = '"S/" #,##0.00'
    HEADER_ROW_HEIGHT: ClassVar[float] = 44.0
    INITIAL_ROW_HEIGHT: ClassVar[float] = 78.0
    HEADER_FONT_SIZE: ClassVar[float] = 14.0
    INITIAL_ROWS: ClassVar[int] = 2
    LINE_HEIGHT: ClassVar[float] = 15.0
    EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT: ClassVar[float] = 7.0
    EXCEL_COLUMN_EXTRA_PIXELS: ClassVar[int] = 5
    TEXT_CELL_PADDING_PIXELS: ClassVar[int] = 8
    INDENT_SPACES: ClassVar[int] = 3
    EXCEL_DPI: ClassVar[float] = 96.0
    IMAGE_MARGIN_PIXELS: ClassVar[int] = 4
    ROW_VERTICAL_MARGIN_PIXELS: ClassVar[int] = 2
    POINTS_PER_INCH: ClassVar[float] = 72.0
    ROW_VERTICAL_MARGIN_POINTS: ClassVar[float] = (
        ROW_VERTICAL_MARGIN_PIXELS * POINTS_PER_INCH / EXCEL_DPI
    )
    BASE_ROW_HEIGHT: ClassVar[float] = LINE_HEIGHT + 2 * ROW_VERTICAL_MARGIN_POINTS
    COLOR_INDICATOR_FONT_SIZE: ClassVar[float] = BODY_FONT_SIZE
    COLOR_INDICATOR_FONT_NAME: ClassVar[str] = BODY_FONT_NAME
    COLOR_INDICATOR_GLYPH: ClassVar[str] = "\u2b24"
    WHITE_COLOR_INDICATOR_GLYPH: ClassVar[str] = "\u25ef"
    WHITE_COLOR_OUTLINE: ClassVar[str] = "FF000000"

    @classmethod
    def export(cls, products: Iterable, filename) -> None:
        product_list = sorted(
            products,
            key=lambda product: cls._alphanumeric_key(
                getattr(product, "category", ""),
            ),
        )
        rows = export_rows(product_list)

        workbook = Workbook()
        sheet = workbook.active
        if sheet is None:
            raise RuntimeError("No se pudo crear la hoja Excel")

        sheet.title = "Productos"
        sheet.sheet_view.showGridLines = False
        for _ in range(cls.INITIAL_ROWS):
            sheet.append([None] * len(cls.EXCEL_HEADERS))
        sheet.append(list(cls.EXCEL_HEADERS))

        for product, row in zip(product_list, rows, strict=True):
            colors, stocks = cls._split_color_stock(
                str(row.get("stock_by_color", "") or "")
            )
            sheet.append(
                [
                    None,
                    row["code"],
                    row["name"],
                    cls._detail_with_source_bold(
                        product,
                        str(row["description"] or ""),
                    ),
                    row["category"],
                    cls._color_text_with_indicators(colors),
                    stocks,
                    row["price_sample"],
                    row["price_hundred"],
                    row["price_thousand"],
                ]
            )

        cls._set_column_widths(sheet)
        cls._style_sheet(sheet)

        with TemporaryDirectory(prefix="fcm_excel_") as temp_dir:
            cls._embed_product_images(
                sheet,
                product_list,
                rows,
                Path(temp_dir),
            )
            raw_workbook = Path(temp_dir) / "catalog_raw.xlsx"
            workbook.save(raw_workbook)
            rich_cells = sum(
                isinstance(cell.value, CellRichText)
                for row_cells in sheet
                for cell in row_cells
            )
            save_with_shared_rich_text(
                raw_workbook,
                filename,
                expected_rich_cells=rich_cells,
            )

    @classmethod
    def _set_column_widths(cls, sheet: Worksheet) -> None:
        for index, header in enumerate(cls.EXCEL_HEADERS, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = (
                cls.COLUMN_WIDTHS[header]
            )

    @classmethod
    def _style_sheet(cls, sheet: Worksheet) -> None:
        header_font = Font(
            name=cls.BODY_FONT_NAME,
            size=cls.HEADER_FONT_SIZE,
            bold=True,
            color=cls.HEADER_TEXT_COLOR,
        )
        header_fill = PatternFill(
            fill_type="solid",
            fgColor=cls.HEADER_FILL_COLOR,
        )
        header_side = Side(
            style="thin",
            color=cls.HEADER_BORDER_COLOR,
        )
        header_border = Border(
            left=header_side,
            right=header_side,
            top=header_side,
            bottom=header_side,
        )

        for cell in sheet[cls.INITIAL_ROWS + 1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.border = header_border
            cell.alignment = Alignment(
                horizontal="center",
                vertical="center",
                wrap_text=cell.value in cls.HEADER_WRAP_HEADERS,
            )
        sheet.row_dimensions[cls.INITIAL_ROWS + 1].height = cls.HEADER_ROW_HEIGHT
        sheet.row_dimensions[2].height = cls.INITIAL_ROW_HEIGHT
        sheet.freeze_panes = f"K{cls.INITIAL_ROWS + 2}"

        for row in range(cls.INITIAL_ROWS + 2, sheet.max_row + 1):
            for header, column in cls._header_index().items():
                cell = sheet.cell(row=row, column=column)
                cell.alignment = cls._data_alignment(header)
                cell.font = Font(
                    name=cls.BODY_FONT_NAME,
                    size=cls.BODY_FONT_SIZE,
                    bold=header in cls.BOLD_DATA_HEADERS,
                    color=(
                        cls.BODY_TEXT_COLOR
                        if header != "Color"
                        else None
                    ),
                )

                if header in cls.PRICE_HEADERS:
                    cell.number_format = cls.LOCAL_CURRENCY_FORMAT
                elif header == "Stock":
                    cell.number_format = "#,##0"

            sheet.row_dimensions[row].height = cls._row_height(sheet, row)

    @classmethod
    def _data_alignment(cls, header: str) -> Alignment:
        if header == "Color":
            return Alignment(
                horizontal="left",
                vertical="center",
                indent=cls.COLOR_INDENT_LEVEL,
                wrap_text=True,
            )
        if header in cls.LEFT_INDENT_HEADERS:
            return Alignment(
                horizontal="left",
                vertical="center",
                indent=cls.INDENT_LEVEL,
                wrap_text=True,
            )
        if header in cls.RIGHT_INDENT_HEADERS:
            return Alignment(
                horizontal="right",
                vertical="center",
                indent=cls.INDENT_LEVEL,
                wrap_text=True,
            )
        if header in cls.PRICE_HEADERS:
            return Alignment(
                horizontal="center",
                vertical="center",
            )
        return Alignment(
            horizontal="center",
            vertical="center",
        )

    @classmethod
    def _row_height(cls, sheet: Worksheet, row: int) -> float:
        header_index = cls._header_index()
        max_lines = 1

        for header in ("Producto", "Detalle", "Categoría"):
            value = str(
                sheet.cell(row=row, column=header_index[header]).value or ""
            )
            max_lines = max(
                max_lines,
                cls._estimate_lines(
                    value,
                    cls.COLUMN_WIDTHS[header],
                    bold=header == "Producto",
                    indent=cls.INDENT_LEVEL,
                ),
            )

        for header in ("Color", "Stock"):
            value = str(
                sheet.cell(row=row, column=header_index[header]).value or ""
            )
            max_lines = max(max_lines, len(value.splitlines()) or 1)

        return max(
            cls.BASE_ROW_HEIGHT,
            max_lines * cls.LINE_HEIGHT + 2 * cls.ROW_VERTICAL_MARGIN_POINTS,
        )

    @classmethod
    def _color_text_with_indicators(cls, color_text: str) -> str | CellRichText:
        colors = color_text.splitlines()
        if not colors:
            return ""

        parts: list[TextBlock] = []
        label_font = InlineFont(
            rFont=cls.BODY_FONT_NAME,
            b=True,
            sz=cls.BODY_FONT_SIZE,
            color=Color(rgb=cls.BODY_TEXT_COLOR),
        )
        for index, color_name in enumerate(colors):
            rgb = cls._stock_indicator_color(color_name).removeprefix("#").upper()
            is_white = rgb == "FFFFFF"
            parts.append(
                TextBlock(
                    InlineFont(
                        rFont=cls.COLOR_INDICATOR_FONT_NAME,
                        b=True,
                        sz=cls.COLOR_INDICATOR_FONT_SIZE,
                        color=Color(
                            rgb=cls.WHITE_COLOR_OUTLINE if is_white else f"FF{rgb}"
                        ),
                    ),
                    (
                        cls.WHITE_COLOR_INDICATOR_GLYPH
                        if is_white
                        else cls.COLOR_INDICATOR_GLYPH
                    ),
                )
            )
            suffix = "\n" if index < len(colors) - 1 else ""
            parts.append(TextBlock(label_font, f" {color_name}{suffix}"))
        return CellRichText(*parts)

    @classmethod
    def _detail_with_source_bold(
        cls, product: Any, description: str
    ) -> str | CellRichText:
        markup = str(getattr(product, "description_html", "") or "").strip()
        if (
            not markup
            or has_redundant_product_color_detail(description)
            or not detail_html_matches_text(markup, description)
        ):
            return description

        bold_ranges = detail_html_bold_ranges(markup, description)
        if not bold_ranges:
            return description

        parts: list[TextBlock] = []
        cursor = 0
        normal_font = InlineFont(
            rFont=cls.BODY_FONT_NAME,
            sz=cls.BODY_FONT_SIZE,
            color=Color(rgb=cls.BODY_TEXT_COLOR),
        )
        bold_font = InlineFont(
            rFont=cls.BODY_FONT_NAME,
            sz=cls.BODY_FONT_SIZE,
            b=True,
            color=Color(rgb=cls.BODY_TEXT_COLOR),
        )
        has_bold = False
        for start, end in bold_ranges:
            if start < cursor or start < 0 or end > len(description):
                continue
            if cursor < start:
                parts.append(TextBlock(normal_font, description[cursor:start]))
            parts.append(TextBlock(bold_font, description[start:end]))
            has_bold = True
            cursor = end
        if cursor < len(description):
            parts.append(TextBlock(normal_font, description[cursor:]))

        if not has_bold:
            return description
        return CellRichText(*parts)

    @staticmethod
    def _stock_indicator_color(color_name: str) -> str:
        known_style = known_stock_color_style(color_name)
        if known_style is not None:
            return known_style[1]

        try:
            rgb = ImageColor.getrgb(color_name)[:3]
        except (TypeError, ValueError):
            normalized = " ".join(color_name.strip().casefold().split())
            hue = sum(
                (index + 1) * ord(character)
                for index, character in enumerate(normalized)
            ) % 360
            rgb = tuple(
                round(channel * 255)
                for channel in hsv_to_rgb(hue / 360, 145 / 255, 210 / 255)
            )
        return "#" + "".join(f"{channel:02x}" for channel in rgb)

    @staticmethod
    def _alphanumeric_key(value: object) -> tuple[tuple[int, object], ...]:
        text = str(value or "").strip().casefold()
        return tuple(
            (0, int(part)) if part.isdigit() else (1, part)
            for part in re.split(r"(\d+)", text)
            if part
        )

    @classmethod
    @lru_cache(maxsize=4)
    def _measurement_font(cls, bold: bool) -> ImageFont.FreeTypeFont | None:
        filename = "calibrib.ttf" if bold else "calibri.ttf"
        pixels = round(cls.BODY_FONT_SIZE * cls.EXCEL_DPI / cls.POINTS_PER_INCH)
        try:
            return ImageFont.truetype(filename, pixels)
        except OSError:
            return None

    @classmethod
    def _estimate_lines(
        cls,
        text: str,
        width: float,
        *,
        bold: bool = False,
        indent: int = 1,
    ) -> int:
        if not text:
            return 1

        font = cls._measurement_font(bold)
        paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if font is None:
            max_chars = max(int(width * 0.9), 1)
            return sum(
                max(1, (len(line) + max_chars - 1) // max_chars)
                for line in paragraphs
            )

        available = max(
            width * cls.EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT
            + cls.EXCEL_COLUMN_EXTRA_PIXELS
            - cls.TEXT_CELL_PADDING_PIXELS
            - font.getlength(" " * cls.INDENT_SPACES * indent),
            1.0,
        )
        count = 0
        for paragraph in paragraphs:
            words = paragraph.split()
            if not words:
                count += 1
                continue
            current = ""
            for word in words:
                candidate = word if not current else f"{current} {word}"
                if font.getlength(candidate) <= available:
                    current = candidate
                    continue
                if current:
                    count += max(1, ceil(font.getlength(current) / available))
                current = word
            count += max(1, ceil(font.getlength(current) / available))
        return count

    @classmethod
    def _embed_product_images(
        cls,
        sheet: Worksheet,
        products: list[Any],
        rows: list[dict[str, object]],
        temp_dir: Path,
    ) -> None:
        for row_number, (product, row) in enumerate(
            zip(products, rows, strict=True),
            start=cls.INITIAL_ROWS + 2,
        ):
            reference = str(row.get("image", "") or "").strip()
            fallback_url = str(
                getattr(product, "image_url", "") or ""
            ).strip()
            if ProductImageExtractor.is_generic_asset(fallback_url):
                continue
            source_path = cls._local_image_path(reference)
            if source_path is None:
                continue

            target_path = temp_dir / f"product_{row_number}.png"
            image = cls._prepare_image(
                source_path,
                target_path,
                sheet,
                row_number,
            )
            if image is None:
                continue

            sheet.add_image(image)

    @classmethod
    def _prepare_image(
        cls,
        source_path: Path,
        target_path: Path,
        sheet: Worksheet,
        row: int,
    ) -> ExcelImage | None:
        cell_width, _current_cell_height = cls._image_cell_size(sheet, row)
        image_width = max(
            cell_width - (2 * cls.IMAGE_MARGIN_PIXELS),
            1,
        )

        try:
            with Image.open(source_path) as source:
                if source.width <= 0 or source.height <= 0:
                    return None

                image_height = max(
                    round(image_width * source.height / source.width),
                    1,
                )
                required_row_height = (
                    (image_height + (2 * cls.ROW_VERTICAL_MARGIN_PIXELS))
                    * cls.POINTS_PER_INCH
                    / cls.EXCEL_DPI
                )
                text_row_height = cls._row_height(sheet, row)
                final_row_height = max(
                    text_row_height,
                    required_row_height,
                    cls.BASE_ROW_HEIGHT,
                )
                # The anchor controls the size shown in Excel. Keep the
                # embedded pixels at source resolution for zoom and print.
                embedded_path = source_path
                if source.format not in {"JPEG", "PNG"}:
                    if (
                        source.format == "GIF"
                        or "A" in source.getbands()
                        or "transparency" in source.info
                    ):
                        source.convert("RGBA").save(target_path, format="PNG")
                        embedded_path = target_path
                    else:
                        embedded_path = target_path.with_suffix(".jpg")
                        source.convert("RGB").save(
                            embedded_path,
                            format="JPEG",
                            quality=95,
                            subsampling=0,
                        )

            image = ExcelImage(str(embedded_path))
        except (OSError, ValueError):
            return None

        sheet.row_dimensions[row].height = final_row_height
        image.width = image_width
        image.height = image_height
        image.anchor = cls._one_cell_anchor(
            cls._header_index()["Imagen"],
            row,
            image_width,
            image_height,
            final_row_height,
        )
        return image

    @classmethod
    def _image_cell_size(
        cls,
        sheet: Worksheet,
        row: int,
    ) -> tuple[int, int]:
        image_column = cls._header_index()["Imagen"]
        column_width = float(
            sheet.column_dimensions[
                get_column_letter(image_column)
            ].width
            or cls.COLUMN_WIDTHS["Imagen"],
        )
        cell_width = max(
            int(column_width * cls.EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT),
            1,
        )

        row_height = sheet.row_dimensions[row].height or cls.BASE_ROW_HEIGHT
        cell_height = max(
            int(row_height * cls.EXCEL_DPI / cls.POINTS_PER_INCH),
            1,
        )
        return cell_width, cell_height

    @classmethod
    def _one_cell_anchor(
        cls,
        column: int,
        row: int,
        width: int,
        height: int,
        row_height_points: float,
    ) -> TwoCellAnchor:
        row_height_px = max(
            round(row_height_points * cls.EXCEL_DPI / cls.POINTS_PER_INCH),
            height,
        )
        vertical_offset_px = max(
            (row_height_px - height) // 2,
            cls.ROW_VERTICAL_MARGIN_PIXELS,
        )
        start_col = column - 1
        start_row = row - 1
        start_col_offset = pixels_to_EMU(cls.IMAGE_MARGIN_PIXELS)
        start_row_offset = pixels_to_EMU(vertical_offset_px)
        end_col_offset = start_col_offset + pixels_to_EMU(width)
        end_row_offset = start_row_offset + pixels_to_EMU(height)

        return TwoCellAnchor(
            editAs="twoCell",
            _from=AnchorMarker(
                col=start_col,
                row=start_row,
                colOff=start_col_offset,
                rowOff=start_row_offset,
            ),
            to=AnchorMarker(
                col=start_col,
                row=start_row,
                colOff=end_col_offset,
                rowOff=end_row_offset,
            ),
        )

    @staticmethod
    def _local_image_path(reference: str) -> Path | None:
        if not reference:
            return None
        candidate = Path(reference)
        if not candidate.is_absolute():
            candidate = resolve_data_path(candidate)
        if candidate.exists() and candidate.is_file():
            return candidate
        return None

    @staticmethod
    def _split_color_stock(value: str) -> tuple[str, str]:
        colors: list[str] = []
        stocks: list[str] = []

        for line in value.splitlines():
            try:
                color_name, stock_text = line.rsplit(":", 1)
            except ValueError:
                color_name = line.strip()
                stock_text = ""

            color_name = color_name.strip()
            stock_text = stock_text.strip()
            if not color_name:
                continue

            colors.append(color_name)
            stocks.append(stock_text)

        return "\n".join(colors), "\n".join(stocks)

    @classmethod
    def _header_index(cls) -> dict[str, int]:
        return {
            header: index
            for index, header in enumerate(cls.EXCEL_HEADERS, start=1)
        }
