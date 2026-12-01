"""Store rich cell text in shared strings for desktop Excel compatibility."""

from __future__ import annotations

import os
import re
from pathlib import Path
from tempfile import mkstemp
from xml.etree import ElementTree
from zipfile import ZipFile

_RICH_INLINE_CELL = re.compile(
    rb'(<c\b[^>]*\bt="inlineStr"[^>]*>)<is>(.*?)</is></c>',
    re.DOTALL,
)
_SHARED_STRINGS_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/"
    "relationships/sharedStrings"
)
_SHARED_STRINGS_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml."
    "sharedStrings+xml"
)


def save_with_shared_rich_text(
    source: Path,
    destination: str | Path,
    *,
    expected_rich_cells: int,
) -> None:
    """Move rich inline strings into the standard shared string table."""
    target = Path(destination)
    items: list[bytes] = []

    def replace_cell(match: re.Match[bytes]) -> bytes:
        body = match.group(2)
        if b"<r>" not in body:
            return match.group(0)
        index = len(items)
        items.append(b"<si>" + body + b"</si>")
        opening = match.group(1).replace(b't="inlineStr"', b't="s"')
        return opening + b"<v>" + str(index).encode("ascii") + b"</v></c>"

    with ZipFile(source) as original:
        sheet = _RICH_INLINE_CELL.sub(
            replace_cell,
            original.read("xl/worksheets/sheet1.xml"),
        )
        if len(items) != expected_rich_cells:
            raise ValueError(
                f"Rich text conversion mismatch: {len(items)} != {expected_rich_cells}"
            )

        replacements = {"xl/worksheets/sheet1.xml": sheet}
        if items:
            if "xl/sharedStrings.xml" in original.namelist():
                raise ValueError("Unexpected shared string table in source workbook")
            relationships = original.read("xl/_rels/workbook.xml.rels")
            next_id = max(
                (int(number) for number in re.findall(rb'Id="rId(\d+)"', relationships)),
                default=0,
            ) + 1
            relation = (
                f'<Relationship Type="{_SHARED_STRINGS_REL}" '
                f'Target="sharedStrings.xml" Id="rId{next_id}"/>'
            ).encode("utf-8")
            if b"</Relationships>" not in relationships:
                raise ValueError("Workbook relationships are malformed")
            replacements["xl/_rels/workbook.xml.rels"] = relationships.replace(
                b"</Relationships>", relation + b"</Relationships>"
            )

            content_types = original.read("[Content_Types].xml")
            override = (
                '<Override PartName="/xl/sharedStrings.xml" '
                f'ContentType="{_SHARED_STRINGS_CONTENT_TYPE}"/>'
            ).encode("utf-8")
            if b"</Types>" not in content_types:
                raise ValueError("Workbook content types are malformed")
            replacements["[Content_Types].xml"] = content_types.replace(
                b"</Types>", override + b"</Types>"
            )
            replacements["xl/sharedStrings.xml"] = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<sst xmlns="http://schemas.openxmlformats.org/'
                'spreadsheetml/2006/main" '
                f'count="{len(items)}" uniqueCount="{len(items)}">'
            ).encode("utf-8") + b"".join(items) + b"</sst>"

        for data in replacements.values():
            ElementTree.fromstring(data)

        descriptor, temporary_name = mkstemp(
            prefix=f".{target.stem}_",
            suffix=".xlsx",
            dir=target.parent,
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with ZipFile(temporary, "w") as output:
                for member in original.infolist():
                    data = replacements.pop(member.filename, None)
                    if data is None:
                        data = original.read(member.filename)
                    output.writestr(
                        member,
                        data,
                    )
                for name, data in replacements.items():
                    output.writestr(name, data)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
