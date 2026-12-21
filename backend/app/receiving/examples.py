"""Демонстрационные файлы на указанную дату."""

import sys
from datetime import date, timedelta
from pathlib import Path

import zxingcpp
from openpyxl import Workbook
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.receiving.documents import HEADER


def matrix(text):
    symbol = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.DataMatrix)
    return Image.fromarray(zxingcpp.write_barcode_to_image(symbol, scale=8))


def make(folder, today):
    folder.mkdir(exist_ok=True, parents=True)
    gtin = "00000000000017"

    def row(batch, days, serials):
        return [
            "INV1",
            batch,
            "Milk",
            "North",
            "1L",
            "Dairy",
            gtin,
            str(today - timedelta(days=5)),
            str(today + timedelta(days=days)),
            100,
            60,
            len(serials),
            "\n".join(f"(01){gtin}(21){n}" for n in serials),
        ]

    rows = [row("A", 1, ["DEMO-A", "DEMO-B"]), row("B", 8, ["DEMO-C"])]

    def workbook(name, items):
        book = Workbook()
        for i, item in enumerate(items):
            sheet = book.create_sheet() if i else book.active
            sheet.append(HEADER)
            sheet.append(item)
        book.save(folder / name)

    def document(name, items, graphics):
        canvas = Canvas(str(folder / name), invariant=True)
        for r in items:
            canvas.setFont("Helvetica", 8)
            canvas.drawString(15, 800, "|".join(HEADER))
            canvas.drawString(
                15, 780, "|".join(map(str, r[:-1])) + "|" + ("@" if graphics else r[-1])
            )
            if graphics:
                for i, text in enumerate(r[-1].splitlines()):
                    canvas.drawImage(
                        ImageReader(matrix(text)), 30 + i * 165, 570, 120, 120
                    )
            canvas.showPage()
        canvas.save()

    workbook("delivery.xlsx", rows)
    document("delivery.pdf", rows, True)
    new = row("C", 4, ["DEMO-D"])
    new[0] = "INV2"
    document("next.pdf", [new], False)
    matrix(rows[0][-1].splitlines()[0]).save(folder / "sample.png")
    workbook("bad-count.xlsx", [rows[0][:-2] + [1, rows[0][-1]]])
    document("bad-date.pdf", [new[:-1] + [new[-1] + "(17)010101"]], False)


if __name__ == "__main__":
    make(
        Path(sys.argv[1]),
        date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date.today(),
    )
