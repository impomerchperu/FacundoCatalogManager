import re
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU
from PIL import Image

from exporters.excel_exporter import ExcelExporter
from models.product import Product


def test_export_writes_requested_layout_and_embeds_image(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    image_path = tmp_path / "FB-100.jpg"
    Image.new("RGB", (120, 180), "white").save(image_path)

    product = Product(
        code="FB-100",
        name="Producto",
        category="Enmicadoras / Laminadoras",
        description="Detalle",
        stock=5,
        color_stock={"Rojo": 3, "Azul": 2},
        price_sample=10,
        price_hundred=90,
        price_thousand=800,
        image_path=str(image_path),
    )

    ExcelExporter.export([product], filename)

    workbook = load_workbook(filename, read_only=False)
    sheet = workbook["Productos"]

    assert sheet.max_row == 4
    assert sheet.row_dimensions[2].height == ExcelExporter.INITIAL_ROW_HEIGHT
    assert sheet.max_column == len(ExcelExporter.EXCEL_HEADERS)
    assert [cell.value for cell in sheet[3]] == list(ExcelExporter.EXCEL_HEADERS)
    assert [cell.value for cell in sheet[4]] == [
        None,
        "FB-100",
        "Producto",
        "Detalle",
        "Enmicadoras / Laminadoras",
        "⬤ Rojo\n⬤ Azul",
        "3\n2",
        10.0,
        90.0,
        800.0,
    ]

    for cell in sheet[3]:
        assert cell.font.bold is True
        assert cell.font.name == ExcelExporter.BODY_FONT_NAME
        assert cell.font.color.rgb == ExcelExporter.HEADER_TEXT_COLOR
        assert cell.alignment.horizontal == "center"
        assert cell.fill.fill_type == "solid"
        assert cell.fill.fgColor.rgb == ExcelExporter.HEADER_FILL_COLOR
        assert cell.border.left.style == "thin"
        assert cell.border.left.color.rgb == ExcelExporter.HEADER_BORDER_COLOR

    assert sheet["A3"].alignment.wrap_text is not True
    assert sheet["H3"].alignment.wrap_text is True
    assert sheet.freeze_panes == "K4"
    assert sheet.sheet_view.showGridLines is False
    assert sheet.sheet_view.pane.xSplit == 10
    assert sheet.sheet_view.pane.ySplit == 3
    assert sheet.column_dimensions["F"].width == 22.21875
    for index, header in enumerate(ExcelExporter.EXCEL_HEADERS, start=1):
        actual_width = sheet.column_dimensions[get_column_letter(index)].width
        assert round(actual_width, 2) == round(
            ExcelExporter.COLUMN_WIDTHS[header],
            2,
        )

    for header in ExcelExporter.BOLD_DATA_HEADERS:
        cell = sheet.cell(
            row=4,
            column=ExcelExporter._header_index()[header],
        )
        assert cell.font.bold is True
    for header, column in ExcelExporter._header_index().items():
        if header != "Color":
            assert sheet.cell(4, column).font.color.rgb == ExcelExporter.BODY_TEXT_COLOR
    for header in {"Detalle", "Categoría"}:
        cell = sheet.cell(
            row=4,
            column=ExcelExporter._header_index()[header],
        )
        assert cell.font.bold is False

    for header in ("Producto", "Detalle", "Categoría"):
        cell = sheet.cell(
            row=4,
            column=ExcelExporter._header_index()[header],
        )
        assert cell.alignment.horizontal == "left"
        assert cell.alignment.indent == ExcelExporter.INDENT_LEVEL
        assert cell.alignment.vertical == "center"
        assert cell.alignment.wrap_text is True

    color_cell = sheet["F4"]
    assert color_cell.alignment.horizontal == "left"
    assert color_cell.alignment.indent == ExcelExporter.COLOR_INDENT_LEVEL
    assert color_cell.alignment.vertical == "center"
    assert color_cell.alignment.wrap_text is True
    assert color_cell.font.color is None

    stock = sheet["G4"]
    assert stock.alignment.horizontal == "right"
    assert stock.alignment.indent == ExcelExporter.INDENT_LEVEL
    assert stock.alignment.vertical == "center"
    assert stock.alignment.wrap_text is True
    assert stock.font.color.rgb == ExcelExporter.BODY_TEXT_COLOR

    for coordinate in ("H4", "I4", "J4"):
        cell = sheet[coordinate]
        assert cell.alignment.horizontal == "center"
        assert cell.alignment.vertical == "center"
        assert cell.number_format == ExcelExporter.LOCAL_CURRENCY_FORMAT

    color = sheet["F4"]
    assert color.alignment.vertical == "center"
    assert color.alignment.wrap_text is True
    assert stock.value.count("\n") == color.value.count("\n")
    assert sheet.row_dimensions[4].height >= 30

    assert sheet.auto_filter.ref is None
    assert len(sheet.tables) == 0

    assert len(sheet._images) == 1
    image = sheet._images[0]
    expected_cell_width = int(
        ExcelExporter.COLUMN_WIDTHS["Imagen"]
        * ExcelExporter.EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT
    )
    expected_width = expected_cell_width - (2 * ExcelExporter.IMAGE_MARGIN_PIXELS)
    expected_height = round(expected_width * 180 / 120)
    assert type(image.anchor).__name__ == "TwoCellAnchor"
    assert image.anchor.editAs == "twoCell"
    assert image.width == 120
    assert image.height == 180
    assert image.anchor._from.col == 0
    assert image.anchor._from.row == 3
    assert image.anchor._from.colOff == pixels_to_EMU(ExcelExporter.IMAGE_MARGIN_PIXELS)
    assert image.anchor._from.rowOff == pixels_to_EMU(
        ExcelExporter.ROW_VERTICAL_MARGIN_PIXELS
    )
    assert image.anchor.to.col == 0
    assert image.anchor.to.row == 3
    assert image.anchor.to.colOff == pixels_to_EMU(
        ExcelExporter.IMAGE_MARGIN_PIXELS + expected_width
    )
    assert image.anchor.to.rowOff == pixels_to_EMU(
        ExcelExporter.ROW_VERTICAL_MARGIN_PIXELS + expected_height
    )

    rich_color = load_workbook(filename, rich_text=True)["Productos"]["F4"].value
    assert isinstance(rich_color, CellRichText)
    markers = [
        part for part in rich_color
        if isinstance(part, TextBlock) and part.text in {"⬤", "◯"}
    ]
    assert [part.text for part in markers] == ["⬤", "⬤"]
    assert [part.font.color.rgb for part in markers] == [
        "FF" + ExcelExporter._stock_indicator_color(name).lstrip("#").upper()
        for name in ("Rojo", "Azul")
    ]
    labels = [
        part for part in rich_color
        if isinstance(part, TextBlock) and part.text not in {"⬤", "◯"}
    ]
    assert [part.text for part in labels] == [" Rojo\n", " Azul"]
    assert all(part.font.color.rgb == ExcelExporter.BODY_TEXT_COLOR for part in labels)
    assert all(part.font.b is True for part in labels)
    with ZipFile(filename) as archive:
        sheet_xml = archive.read("xl/worksheets/sheet1.xml")
        shared_xml = archive.read("xl/sharedStrings.xml")
    assert re.search(rb'<c r="F4"[^>]*t="s"><v>\d+</v></c>', sheet_xml)
    assert b'<color rgb="' in shared_xml

def test_export_preserves_source_encoded_detail_bold_only(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    products = [
        Product(
            code="FB-BOLD",
            name="Detalle con etiqueta",
            category="Categoría",
            description="Material: Poliuretano.\nPeso: 20 g.",
            description_html=(
                "<p><strong>Material:</strong> Poliuretano.</p>"
                "<p><b>Peso:</b> 20 g.</p>"
            ),
        ),
        Product(
            code="FB-PLAIN",
            name="Detalle sin formato",
            category="Categoría",
            description="Medida: 10 cm.",
            description_html="<p>Medida: 10 cm.</p>",
        ),
    ]

    ExcelExporter.export(products, filename)

    workbook = load_workbook(filename, rich_text=True)
    sheet = workbook["Productos"]
    detail = sheet["D4"].value
    assert isinstance(detail, CellRichText)
    assert str(detail) == "Material: Poliuretano.\nPeso: 20 g."
    assert [
        part.text
        for part in detail
        if isinstance(part, TextBlock) and part.font.b is True
    ] == ["Material:", "Peso:"]
    assert all(
        part.font.color.rgb == ExcelExporter.BODY_TEXT_COLOR
        for part in detail
        if isinstance(part, TextBlock)
    )
    assert any(
        isinstance(part, TextBlock) and part.font.b is not True
        for part in detail
    )
    assert sheet["D5"].value == "Medida: 10 cm."
    assert sheet["D5"].font.color.rgb == ExcelExporter.BODY_TEXT_COLOR


def test_export_starts_with_alphanumeric_category_order(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    products = [
        Product(
            code="B-10",
            name="Producto 10",
            category="10 Accesorios",
        ),
        Product(
            code="A-2",
            name="Producto 2",
            category="2 Accesorios",
        ),
        Product(
            code="C-1",
            name="Producto C",
            category="Bolsas / Mochilas",
        ),
        Product(
            code="D-1",
            name="Producto D",
            category="Antiestres",
        ),
    ]

    ExcelExporter.export(products, filename)

    workbook = load_workbook(filename)
    sheet = workbook["Productos"]

    categories = [
        sheet.cell(row=row, column=5).value
        for row in range(4, 8)
    ]
    assert categories == [
        "2 Accesorios",
        "10 Accesorios",
        "Antiestres",
        "Bolsas / Mochilas",
    ]
    assert sheet.row_dimensions[4].height == (
        ExcelExporter.LINE_HEIGHT
        + 2 * ExcelExporter.ROW_VERTICAL_MARGIN_PIXELS
        * ExcelExporter.POINTS_PER_INCH / ExcelExporter.EXCEL_DPI
    )


def test_export_scales_images_to_column_width_preserving_ratio(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    image_path_a = tmp_path / "FB-200.jpg"
    image_path_b = tmp_path / "FB-201.jpg"
    Image.new("RGB", (100, 200), "white").save(image_path_a)
    Image.new("RGB", (200, 100), "white").save(image_path_b)

    products = [
        Product(
            code="FB-200",
            name="Producto A",
            category="Categoría",
            description="Detalle",
            image_path=str(image_path_a),
        ),
        Product(
            code="FB-201",
            name="Producto B",
            category="Categoría",
            description="Detalle",
            image_path=str(image_path_b),
        ),
    ]

    ExcelExporter.export(products, filename)

    workbook = load_workbook(filename)
    sheet = workbook["Productos"]

    expected_cell_width = int(
        ExcelExporter.COLUMN_WIDTHS["Imagen"]
        * ExcelExporter.EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT
    )
    expected_image_width = expected_cell_width - (
        2 * ExcelExporter.IMAGE_MARGIN_PIXELS
    )
    expected_first_height = round(expected_image_width * 200 / 100)
    expected_second_height = round(expected_image_width * 100 / 200)

    assert len(sheet._images) == 2
    assert [image.width for image in sheet._images] == [100, 200]
    assert [image.height for image in sheet._images] == [200, 100]
    assert [
        image.anchor.to.colOff - image.anchor._from.colOff
        for image in sheet._images
    ] == [pixels_to_EMU(expected_image_width)] * 2
    assert [
        image.anchor.to.rowOff - image.anchor._from.rowOff
        for image in sheet._images
    ] == [
        pixels_to_EMU(expected_first_height),
        pixels_to_EMU(expected_second_height),
    ]

    first_row_height_px = round(
        (sheet.row_dimensions[4].height or 0)
        * ExcelExporter.EXCEL_DPI
        / ExcelExporter.POINTS_PER_INCH
    )
    second_row_height_px = round(
        (sheet.row_dimensions[5].height or 0)
        * ExcelExporter.EXCEL_DPI
        / ExcelExporter.POINTS_PER_INCH
    )
    assert first_row_height_px == expected_first_height + (
        2 * ExcelExporter.ROW_VERTICAL_MARGIN_PIXELS
    )
    assert second_row_height_px == expected_second_height + (
        2 * ExcelExporter.ROW_VERTICAL_MARGIN_PIXELS
    )
    assert first_row_height_px > second_row_height_px


def test_export_keeps_embedded_image_pixels_at_source_resolution(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    jpeg_path = tmp_path / "original.jpg"
    webp_path = tmp_path / "original.webp"
    transparent_path = tmp_path / "transparent.webp"
    source_size = (640, 480)

    Image.new("RGB", source_size, "#6090c0").save(jpeg_path, quality=94)
    Image.new("RGB", source_size, "#6090c0").save(webp_path, format="WEBP")
    Image.new("RGBA", source_size, (96, 144, 192, 128)).save(
        transparent_path,
        format="WEBP",
        lossless=True,
    )
    products = [
        Product(code=f"FB-{index}", name="Producto", image_path=str(path))
        for index, path in enumerate(
            (jpeg_path, webp_path, transparent_path),
            start=1,
        )
    ]

    ExcelExporter.export(products, filename)

    sheet = load_workbook(filename)["Productos"]
    display_width = int(
        ExcelExporter.COLUMN_WIDTHS["Imagen"]
        * ExcelExporter.EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT
    ) - 2 * ExcelExporter.IMAGE_MARGIN_PIXELS
    assert [image.width for image in sheet._images] == [source_size[0]] * 3
    assert [image.height for image in sheet._images] == [source_size[1]] * 3
    assert [
        image.anchor.to.colOff - image.anchor._from.colOff
        for image in sheet._images
    ] == [pixels_to_EMU(display_width)] * 3
    display_height = round(display_width * source_size[1] / source_size[0])
    assert [
        image.anchor.to.rowOff - image.anchor._from.rowOff
        for image in sheet._images
    ] == [pixels_to_EMU(display_height)] * 3

    with ZipFile(filename) as archive:
        assert archive.read("xl/media/image1.jpeg") == jpeg_path.read_bytes()
        for media_name, expected_format in (
            ("xl/media/image2.jpeg", "JPEG"),
            ("xl/media/image3.png", "PNG"),
        ):
            with Image.open(BytesIO(archive.read(media_name))) as embedded:
                assert embedded.size == source_size
                assert embedded.format == expected_format
                if expected_format == "PNG":
                    assert embedded.getpixel((0, 0))[3] == 128


def test_export_uses_only_local_non_placeholder_images(tmp_path):
    valid_path = tmp_path / "real.webp"
    placeholder_path = tmp_path / "placeholder.png"
    Image.new("RGB", (640, 480), "#6090c0").save(valid_path, format="WEBP")
    Image.new("RGB", (497, 337), "white").save(placeholder_path)
    products = [
        Product(code="FB-1", name="Válido", image_path=str(valid_path)),
        Product(
            code="FB-2", name="Placeholder",
            image_path=str(placeholder_path),
            image_url="https://site.test/uploads/Nuevo-Producto.png",
        ),
        Product(
            code="FB-3", name="Sin archivo local",
            image_url="https://site.test/uploads/FB-3.webp",
        ),
    ]
    filename = tmp_path / "catalogo.xlsx"

    ExcelExporter.export(products, filename)

    sheet = load_workbook(filename)["Productos"]
    assert len(sheet._images) == 1
    assert sheet._images[0].anchor._from.row == 3
    with ZipFile(filename) as archive:
        assert len([name for name in archive.namelist() if name.startswith("xl/media/")]) == 1


def test_export_preserves_multiple_color_stock_lines_at_same_height(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    product = Product(
        code="FB-200",
        name="Producto",
        category="Categoría",
        description="Detalle",
        color_stock={
            "Acero inoxidable": 100,
            "Amarillo fluorescente": 25,
            "Plateado": 8,
            "Blanco": 3,
        },
    )

    ExcelExporter.export([product], filename)

    workbook = load_workbook(filename)
    sheet = workbook["Productos"]

    assert sheet["F4"].value == (
        "⬤ Acero inoxidable\n"
        "⬤ Amarillo fluorescente\n"
        "⬤ Plateado\n"
        "◯ Blanco"
    )
    assert sheet["G4"].value == "100\n25\n8\n3"
    assert sheet["F4"].alignment.vertical == "center"
    assert sheet["G4"].alignment.vertical == "center"
    assert sheet["F4"].alignment.horizontal == "left"
    assert sheet["G4"].alignment.horizontal == "right"
    assert sheet["F4"].alignment.indent == ExcelExporter.COLOR_INDENT_LEVEL
    assert sheet["F4"].alignment.wrap_text is True
    assert sheet["G4"].alignment.indent == ExcelExporter.INDENT_LEVEL
    assert sheet["G4"].alignment.wrap_text is True
    assert sheet["F4"].font.color is None
    assert sheet["G4"].font.color.rgb == ExcelExporter.BODY_TEXT_COLOR
    assert sheet.row_dimensions[4].height == (
        4 * ExcelExporter.LINE_HEIGHT
        + 2 * ExcelExporter.ROW_VERTICAL_MARGIN_POINTS
    )
    assert sheet._images == []
    rich_color = load_workbook(filename, rich_text=True)["Productos"]["F4"].value
    assert isinstance(rich_color, CellRichText)
    markers = [
        part for part in rich_color
        if isinstance(part, TextBlock) and part.text in {"⬤", "◯"}
    ]
    assert [part.text for part in markers] == ["⬤", "⬤", "⬤", "◯"]
    assert markers[-1].font.color.rgb == ExcelExporter.WHITE_COLOR_OUTLINE


def test_export_with_no_products_creates_only_headers(tmp_path):
    filename = tmp_path / "catalogo.xlsx"

    ExcelExporter.export([], filename)

    workbook = load_workbook(filename)
    sheet = workbook["Productos"]

    assert [cell.value for cell in sheet[3]] == list(ExcelExporter.EXCEL_HEADERS)
    assert sheet.max_column == len(ExcelExporter.EXCEL_HEADERS)
    assert sheet.max_row == 3
    assert len(sheet.tables) == 0
    assert sheet.auto_filter.ref is None


def test_export_row_height_uses_largest_text_or_image(tmp_path):
    filename = tmp_path / "catalogo.xlsx"
    tall_image_path = tmp_path / "tall.jpg"
    Image.new("RGB", (100, 300), "white").save(tall_image_path)

    long_description = "Detalle muy extenso " * 100
    products = [
        Product(
            code="FB-300",
            name="Producto imagen",
            description="Corto",
            category="Categoría",
            image_path=str(tall_image_path),
        ),
        Product(
            code="FB-301",
            name="Producto texto",
            description=long_description,
            category="Categoría",
        ),
    ]

    ExcelExporter.export(products, filename)

    workbook = load_workbook(filename)
    sheet = workbook["Productos"]

    expected_cell_width = int(
        ExcelExporter.COLUMN_WIDTHS["Imagen"]
        * ExcelExporter.EXCEL_COLUMN_PIXELS_PER_WIDTH_UNIT
    )
    image_width = expected_cell_width - (
        2 * ExcelExporter.IMAGE_MARGIN_PIXELS
    )
    image_height = round(image_width * 300 / 100)
    image_required_height = (
        (image_height + (2 * ExcelExporter.ROW_VERTICAL_MARGIN_PIXELS))
        * ExcelExporter.POINTS_PER_INCH
        / ExcelExporter.EXCEL_DPI
    )
    text_lines = ExcelExporter._estimate_lines(
        long_description,
        ExcelExporter.COLUMN_WIDTHS["Detalle"],
    )
    text_required_height = max(
        ExcelExporter.BASE_ROW_HEIGHT,
        text_lines * ExcelExporter.LINE_HEIGHT
        + 2 * ExcelExporter.ROW_VERTICAL_MARGIN_POINTS,
    )

    image_row_height = sheet.row_dimensions[4].height or 0
    text_row_height = sheet.row_dimensions[5].height or 0

    assert image_row_height == image_required_height
    assert text_row_height == text_required_height
    assert text_row_height > image_row_height


def test_text_height_uses_glyph_width_instead_of_character_count(monkeypatch):
    class ProportionalFont:
        @staticmethod
        def getlength(text):
            return sum(12 if char == "W" else 3 if char == "i" else 4 for char in text)

    monkeypatch.setattr(
        ExcelExporter,
        "_measurement_font",
        classmethod(lambda cls, bold: ProportionalFont()),
    )

    assert ExcelExporter._estimate_lines("iiii iiii", 8, indent=0) == 1
    assert ExcelExporter._estimate_lines("WWWW WWWW", 8, indent=0) == 2
