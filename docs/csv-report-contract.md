# CSV and report contract

Status: version 1 contract implemented in [CSV processing](../support/csv_report.py) and [report verification](../support/processing.py), with hand-calculated fixtures and boundary checks in the test suite.

## Upload and validation

The demo input is UTF-8 CSV with an optional UTF-8 byte-order mark and standard quoted fields. LF and CRLF line endings are accepted. The immutable input hash is SHA-256 of the original uploaded bytes, before decoding or trimming. Each job stores an explicit `csv_locale` (`en` by default); its producer and independent verifier use that same profile. The English profile retains comma delimiters. Other profiles accept comma or semicolon, identified from the header only. See [all language profiles](multilingual-support.md).

The header contains exactly `record_id`, `category`, and `amount`, or the selected profile's native aliases, each once, in any order. Header names are case-sensitive; leading and trailing whitespace is removed. Aliases map to canonical names before duplicate detection, so `amount` and its native alias cannot both appear. Duplicate or unknown columns, extra row fields, and missing required values are rejected. Empty data lines may be skipped; a file with no data rows is invalid. A missing or repeated header is invalid.

Initial demo limits are 1 MiB per upload and 10,000 non-empty data rows. These are configurable limits to be enforced during parsing, not measured server capacity claims. Input parsing and arithmetic are deterministic application operations.

| Field | Validation |
| --- | --- |
| `record_id` | Strip surrounding whitespace; 1-64 Unicode letters, numbers or combining marks, underscores or hyphens; unique by exact remaining string; control and bidi-format characters rejected |
| `category` | Strip surrounding whitespace; 1-64 characters; category identity uses the remaining exact string, including case |
| `amount` | Strip surrounding whitespace; a non-negative decimal with up to 10 integer digits and at most 2 fractional digits |

After the selected profile's explicit numeric normalization, accepted amount syntax is `^(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?$`. Persian maps Persian/Arabic digits and `٫`; Dutch/German allow a decimal comma when no decimal point is present; Japanese applies NFKC to numeric cells. Canonical ASCII decimal points remain accepted. Negative values, exponent notation, thousands separators, mixed comma/point formats, non-finite values, and excess fractional digits are rejected. A decimal comma inside comma-delimited CSV must be quoted. Arithmetic uses exact decimal values, with sufficient precision for all allowed rows; canonical JSON amounts always have two fractional digits and ASCII digits.

Validation errors use structured codes such as `INVALID_ENCODING`, `INVALID_CSV`, `FILE_TOO_LARGE`, `TOO_MANY_ROWS`, `EMPTY_INPUT`, `MISSING_COLUMN`, `DUPLICATE_COLUMN`, `UNEXPECTED_COLUMN`, `INVALID_FIELD_COUNT`, `INVALID_VALUE`, and `DUPLICATE_RECORD_ID`. An error includes the field and a row number when applicable; row 1 is the header. Tool-visible errors omit raw customer row contents.

## Report

The report artifact is JSON containing a `schema_version`, `job_id`, `attempt_id`, `input_sha256`, and `content`. These identifiers and hashes are generated or checked by the backend.

`content` contains `row_count`, `total_amount`, and `categories`. Each category item contains `category`, `row_count`, and `total_amount`. Categories are sorted by their exact string using Unicode code-point order. Totals are computed from validated input, with amounts serialized as decimal strings with two fractional digits. IDs may differ between attempts; `content` must remain deterministic for the same validated input.

For example:

```csv
record_id,category,amount
r-001,books,12.50
r-002,books,7.50
r-003,tools,10.00
```

Expected report content:

```json
{
  "row_count": 3,
  "total_amount": "30.00",
  "categories": [
    { "category": "books", "row_count": 2, "total_amount": "20.00" },
    { "category": "tools", "row_count": 1, "total_amount": "10.00" }
  ]
}
```

## Independent verification

The verifier first checks organization ownership, the ticket's current job, the successful producing attempt, and the immutable input hash. It reads the artifact and validates all required fields and types.

It then recomputes expected counts and exact totals from the immutable input and compares the full `content`, including category membership, order, and totals. Production code and evaluation fixtures must include independently authored expected results so a shared calculator bug does not silently validate itself. Hand-calculated examples and boundary cases will be part of Phase 2 integration checks.

Missing, unreadable, malformed, mismatched, or incorrect artifacts fail verification. A job's `succeeded` flag alone cannot resolve a ticket. Successful verification is persisted with its own identifier and timestamp.
