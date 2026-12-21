"""Локальные адаптеры одного строгого шаблона, без хранения файла."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from threading import Lock
from zipfile import ZipFile

import pypdfium2 as pdf
import zxingcpp
from defusedxml.ElementTree import iterparse
from fastapi import HTTPException
from openpyxl import load_workbook
from PIL import Image

from app.modules.datamatrix.parser import parse, valid

HEADER = [
    "document",
    "lot",
    "name",
    "producer",
    "pack",
    "category",
    "gtin",
    "made",
    "expires",
    "base",
    "cost",
    "quantity",
    "codes",
]
MAX_BYTES = 5 * 1024 * 1024
PDF_LOCK = Lock()


def limit(condition):
    if condition:
        raise HTTPException(413, "Превышен лимит накладной")


def decode(image):
    limit(image.width * image.height > 6000000)
    return [
        x.bytes.decode("ascii")
        for x in zxingcpp.read_barcodes(
            image, formats=zxingcpp.BarcodeFormat.DataMatrix
        )
    ]


def pdf_rows(blob):
    # PDFium требует последовательных вызовов даже для разных документов.
    with PDF_LOCK, pdf.PdfDocument(blob) as doc:
        limit(len(doc) > 12)
        for page in doc:
            w, h = page.get_size()
            limit(w * h * 9 > 6000000 or max(w, h) > 2400)
            text = page.get_textpage().get_text_bounded()
            limit(len(text) > 100000)
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            if not lines or lines[0].split("|") != HEADER:
                raise ValueError(
                    "Нет текстового заголовка PDF или неподдерживаемая разметка"
                )
            rows = [line.split("|") for line in lines[1:]]
            if any(len(r) != len(HEADER) for r in rows):
                raise ValueError("Проверьте разделители и переносы строк PDF")
            graphics = decode(page.render(scale=3).to_pil())
            for code in graphics:
                gtin = parse(code).gtin
                targets = [r for r in rows if r[6] == gtin and r[-1].startswith("@")]
                if len(targets) != 1:
                    raise ValueError(
                        "Нельзя однозначно связать графический код со строкой PDF"
                    )
                targets[0][-1] += "\n" + code
            for r in rows:
                if r[-1].startswith("@"):
                    if r[-1].split("\n")[0] != "@":
                        raise ValueError("Ожидается метка @ для изображений")
                    r[-1] = r[-1][1:].strip()
                yield r


def excel_rows(blob):
    with ZipFile(BytesIO(blob)) as archive:
        entries = archive.infolist()
        limit(
            len(entries) > 300 or sum(e.file_size for e in entries) > 20 * 1024 * 1024
        )
        limit(
            sum(
                e.filename.startswith("xl/worksheets/sheet")
                and e.filename.endswith(".xml")
                for e in entries
            )
            > 8
        )
        pixels = 0
        for entry in entries:
            name = entry.filename.lower()
            if "vbaproject" in name or "externallinks" in name or "embeddings" in name:
                raise ValueError("Активное содержимое не поддерживается")
            if name.startswith("xl/media/"):
                with Image.open(BytesIO(archive.read(entry))) as img:
                    pixels += img.width * img.height
                    limit(img.width * img.height > 6000000 or pixels > 24000000)
            if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                cells = 0
                with archive.open(entry) as part:
                    for _, node in iterparse(part):
                        tag = node.tag.rsplit("}", 1)[-1]
                        if tag in {"mergeCell", "f", "oleObject"}:
                            raise ValueError(
                                "Проверьте формулы, объекты и объединённые ячейки"
                            )
                        if tag == "c":
                            cells += 1
                            limit(cells > 15000)
                        node.clear()
    book = load_workbook(BytesIO(blob), keep_links=False)
    limit(len(book.worksheets) > 8)
    for sheet in book:
        limit(
            sheet.max_row > 501
            or sheet.max_column > len(HEADER)
            or len(sheet._images) > 30
        )
        if [c.value for c in sheet[1]] != HEADER:
            raise ValueError("Проверьте заголовок каждого листа XLSX")
        pics = {}
        for image in sheet._images:
            anchor = image.anchor._from
            if anchor.col != len(HEADER) - 1 or not 1 <= anchor.row < sheet.max_row:
                raise ValueError("Изображение вне строки кодов")
            codes = decode(Image.open(BytesIO(image._data())))
            if not codes:
                raise ValueError("Не удалось прочитать изображение XLSX")
            pics.setdefault(anchor.row + 1, []).extend(codes)
        for number, cells in enumerate(sheet.iter_rows(min_row=2), 2):
            if any(c.data_type in ("f", "e") for c in cells):
                raise ValueError("Формулы и ошибки ячеек запрещены")
            row = [c.value for c in cells]
            if number in pics:
                if row[-1] not in ("@", None):
                    raise ValueError("Смешаны текст и изображение XLSX")
                row[-1] = "\n".join(pics[number])
            if any(v is not None for v in row):
                yield row


def amount(value):
    v = Decimal(value.replace(",", "."))
    if not v.is_finite() or not 0 < v <= 999999 or v.as_tuple().exponent < -2:
        raise ValueError("Проверьте цены с точностью до копейки")
    return int(v * 100)


def classify(name):
    for word, label in [
        ("молоко", "Молочные"),
        ("кефир", "Молочные"),
        ("хлеб", "Хлеб"),
        ("батон", "Хлеб"),
    ]:
        if name.casefold().startswith(word):
            return label
    return None


def normalize(values, number, today, known):
    def cell(v):
        if isinstance(v, datetime):
            return v.date().isoformat()
        return str(v).strip(" \t\r\n") if v is not None else ""

    r = dict(zip(HEADER, map(cell, values), strict=True))
    raw = r.pop("codes")
    codes = raw.replace("\r", "").split("\n") if raw else []
    r.update(row=number, status="ok", issues=[], codes_count=len(codes), codes=[])
    if not r["category"]:
        r["category"] = classify(r["name"])
        if r["category"]:
            r["issues"].append("Категория предложена по названию")
    try:
        if not r["category"]:
            raise ValueError("Уточните категорию в файле")
        if any(not r[k] or len(r[k]) > 100 for k in HEADER[:8]) or len(r["pack"]) > 40:
            raise ValueError("Проверьте обязательные поля и длину текста")
        valid(r["gtin"])
        r["base"] = amount(r["base"])
        r["cost"] = amount(r["cost"])
        qty = r["quantity"]
        r["quantity"] = None
        if not qty.isdecimal() or len(qty) > 5 or not 0 < int(qty) == len(codes):
            raise ValueError("Количество должно совпадать с числом кодов")
        r["quantity"] = int(qty)
        marks = [parse(text) for text in codes]
        if any(m.gtin != r["gtin"] for m in marks):
            raise ValueError("GTIN не совпадает с кодом")
        dates = {m.expiry for m in marks if m.expiry}
        r["source"] = "document" if r["expires"] else "mark"
        if r["expires"]:
            dates.add(r["expires"])
        if not dates and (r["gtin"], r["lot"]) in known:
            dates.add(known[r["gtin"], r["lot"]])
            r["source"] = "lot"
        if len(dates) != 1:
            raise ValueError("Срок отсутствует или не совпадает")
        r["expires"] = dates.pop()
        try:
            made = date.fromisoformat(r["made"])
            expiry = date.fromisoformat(r["expires"])
        except ValueError:
            raise ValueError("Проверьте формат дат") from None
        if made > min(today, expiry):
            raise ValueError("Некорректная дата выпуска")
        r["made"], r["expires"] = made.isoformat(), expiry.isoformat()
        r["codes"] = [m.gtin + ":" + m.serial for m in marks]
    except (ValueError, InvalidOperation) as exc:
        r["status"] = "error"
        r["issues"].append(
            str(exc) if isinstance(exc, ValueError) else "Проверьте стоимость"
        )
    if not isinstance(r["quantity"], int):
        r["quantity"] = None
    return r


def extract(blob, filename, today, known=None):
    limit(len(blob) > MAX_BYTES)
    if filename.lower().endswith(".xlsx") and blob.startswith(b"PK\x03\x04"):
        reader = excel_rows
    elif filename.lower().endswith(".pdf") and blob.startswith(b"%PDF-"):
        reader = pdf_rows
    else:
        raise HTTPException(415, "Загрузите XLSX или PDF")
    result = []
    codes = 0
    try:
        for i, row in enumerate(reader(blob), 2):
            limit(i > 501 or len(str(row)) > 64000)
            r = normalize(row, i, today, known or {})
            codes += r["codes_count"]
            limit(codes > 3000)
            result.append(r)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - внешние декодеры, исключения не уходят в API
        msg = (
            str(exc)
            if type(exc) is ValueError
            and str(exc).startswith(
                (
                    "Нет текстового",
                    "Проверьте",
                    "Нельзя",
                    "Формулы",
                    "Активное",
                    "Изображение",
                    "Не удалось",
                )
            )
            else "Не удалось разобрать накладную по шаблону"
        )
        raise HTTPException(422, msg) from None
    if not result:
        raise HTTPException(422, "Нет строк поставки")
    return result
