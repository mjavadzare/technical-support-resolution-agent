"""Bounded CSV validation and deterministic report calculation, without model calls."""

import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

from support.i18n import LANGUAGES
from support.locale_formats import canonical_amount, delimiter_for, header_name, valid_identifier

COLUMNS = frozenset({"record_id", "category", "amount"})
AMOUNT = re.compile(r"(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?")


class CsvValidationError(ValueError):
    def __init__(self, code, message, *, row=None, field=None):
        self.issue = {"code": code, "message": message}
        if row is not None:
            self.issue["row"] = row
        if field is not None:
            self.issue["field"] = field
        super().__init__(message)


@dataclass(frozen=True)
class CsvRow:
    record_id: str
    category: str
    amount: Decimal


@dataclass(frozen=True)
class ParsedCsv:
    input_sha256: str
    rows: tuple[CsvRow, ...]


def parse_csv(raw: bytes, *, max_bytes=1_048_576, max_rows=10_000, csv_locale="en") -> ParsedCsv:
    if csv_locale not in LANGUAGES:
        raise ValueError("Unsupported CSV locale.")
    if max_bytes < 1 or max_rows < 1:
        raise ValueError("CSV limits must be positive.")
    if len(raw) > max_bytes:
        raise CsvValidationError("FILE_TOO_LARGE", "Upload exceeds the configured byte limit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvValidationError("INVALID_ENCODING", "The CSV must use UTF-8 encoding.") from exc
    if "\x00" in text:
        raise CsvValidationError("INVALID_CSV", "Null characters are not accepted.")
    reader = csv.reader(
        io.StringIO(text, newline=""), strict=True, delimiter=delimiter_for(text, csv_locale)
    )
    try:
        header = next(reader, None)
        if not header:
            raise CsvValidationError("EMPTY_INPUT", "A header and data rows are required.")
        header = [header_name(column, csv_locale) for column in header]
        if len(set(header)) != len(header):
            raise CsvValidationError("DUPLICATE_COLUMN", "Header names must be unique.", row=1)
        missing = COLUMNS - set(header)
        if missing:
            field = sorted(missing)[0]
            raise CsvValidationError(
                "MISSING_COLUMN", f"Required column {field} is missing.", row=1, field=field
            )
        if set(header) - COLUMNS:
            raise CsvValidationError("UNEXPECTED_COLUMN", "The header has unknown columns.", row=1)
        rows, seen = [], set()
        for number, cells in enumerate(reader, start=2):
            if not cells:
                continue
            if len(rows) >= max_rows:
                raise CsvValidationError(
                    "TOO_MANY_ROWS", "The data row limit was exceeded.", row=number
                )
            if len(cells) != len(header):
                raise CsvValidationError(
                    "INVALID_FIELD_COUNT", "The row does not match the header.", row=number
                )
            values = dict(zip(header, (cell.strip() for cell in cells), strict=True))
            if not valid_identifier(values["record_id"]):
                raise CsvValidationError(
                    "INVALID_VALUE", "Invalid record identifier.", row=number, field="record_id"
                )
            if values["record_id"] in seen:
                raise CsvValidationError(
                    "DUPLICATE_RECORD_ID",
                    "Record identifiers must be unique.",
                    row=number,
                    field="record_id",
                )
            if not 1 <= len(values["category"]) <= 64:
                raise CsvValidationError(
                    "INVALID_VALUE",
                    "Category must contain 1-64 characters.",
                    row=number,
                    field="category",
                )
            values["amount"] = canonical_amount(values["amount"], csv_locale)
            if not AMOUNT.fullmatch(values["amount"]):
                raise CsvValidationError(
                    "INVALID_VALUE",
                    "Amount must be a non-negative decimal with at most two fractional digits.",
                    row=number,
                    field="amount",
                )
            seen.add(values["record_id"])
            rows.append(CsvRow(values["record_id"], values["category"], Decimal(values["amount"])))
    except csv.Error as exc:
        raise CsvValidationError("INVALID_CSV", "The CSV structure is malformed.") from exc
    if not rows:
        raise CsvValidationError("EMPTY_INPUT", "At least one data row is required.")
    return ParsedCsv(hashlib.sha256(raw).hexdigest(), tuple(rows))


def cents(amount: Decimal) -> int:
    numerator, denominator = amount.as_integer_ratio()
    return numerator * 100 // denominator


def decimal_string(value: int) -> str:
    return f"{value // 100}.{value % 100:02d}"


def build_content(parsed: ParsedCsv) -> dict:
    totals = defaultdict(int)
    counts = Counter()
    for row in parsed.rows:
        totals[row.category] += cents(row.amount)
        counts[row.category] += 1
    return {
        "row_count": len(parsed.rows),
        "total_amount": decimal_string(sum(totals.values())),
        "categories": [
            {
                "category": category,
                "row_count": counts[category],
                "total_amount": decimal_string(totals[category]),
            }
            for category in sorted(totals)
        ],
    }
