"""Explicit CSV profiles. No guessing decimal or thousands separators from data."""

import csv
import io
import unicodedata

from support.i18n import LANGUAGES

HEADERS = {
    "en": ("record_id", "category", "amount"),
    "fa": ("شناسه_رکورد", "دسته", "مبلغ"),
    "nl": ("recordnummer", "categorie", "bedrag"),
    "de": ("datensatz_id", "kategorie", "betrag"),
    "ja": ("レコードID", "カテゴリ", "金額"),
    "ar": ("معرف_السجل", "الفئة", "المبلغ"),
}


def header_name(value, locale):
    aliases = dict(zip(HEADERS[locale], HEADERS["en"], strict=True))
    return aliases.get(value.strip(), value.strip())


def delimiter_for(text, locale):
    if locale == "en":
        return ","
    first = text.splitlines()[0] if text else ""
    for delimiter in (",", ";"):
        try:
            fields = next(csv.reader([first], delimiter=delimiter, strict=True))
        except (csv.Error, StopIteration):
            continue
        if len(fields) > 1 and any(header_name(v, locale) in HEADERS["en"] for v in fields):
            return delimiter
    return ","


def canonical_amount(value, locale):
    if locale in {"fa", "ar"}:
        value = value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789."))
    elif locale == "ja":
        value = unicodedata.normalize("NFKC", value)
    elif locale in {"nl", "de"} and "." not in value:
        value = value.replace(",", ".")
    return value


def valid_identifier(value):
    return 1 <= len(value) <= 64 and all(
        char in "_-" or unicodedata.category(char)[0] in "LNM" for char in value
    )


def display_decimal(value, locale):
    if locale == "fa":
        return value.translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫"))
    if locale == "ar":
        return value.translate(str.maketrans("0123456789.", "٠١٢٣٤٥٦٧٨٩٫"))
    return value.replace(".", ",") if locale in {"nl", "de"} else value


def sample_csv(locale, *, invalid=False):
    if locale not in LANGUAGES:
        raise ValueError("Unsupported CSV locale.")
    categories = {
        "en": ("books", "tools"),
        "fa": ("کتاب", "ابزار"),
        "nl": ("boeken", "gereedschap"),
        "de": ("Bücher", "Werkzeuge"),
        "ja": ("書籍", "工具"),
        "ar": ("كتب", "أدوات"),
    }[locale]
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";" if locale in {"nl", "de"} else ",")
    writer.writerow(HEADERS[locale][:2] if invalid else HEADERS[locale])
    for index, (category, amount) in enumerate(
        [(categories[0], "12.50"), (categories[0], "7.50"), (categories[1], "10.00")], 1
    ):
        row = [str(index), category, display_decimal(amount, locale)]
        writer.writerow(row[:2] if invalid else row)
    return output.getvalue().encode("utf-8-sig")
