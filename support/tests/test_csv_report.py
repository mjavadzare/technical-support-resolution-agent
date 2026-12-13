import hashlib
from decimal import localcontext

from django.test import SimpleTestCase

from support.csv_report import CsvValidationError, build_content, parse_csv

VALID_CSV = b"record_id,category,amount\nr-001,books,12.50\nr-002,books,7.50\nr-003,tools,10.00\n"
EXPECTED_CONTENT = {
    "row_count": 3,
    "total_amount": "30.00",
    "categories": [
        {"category": "books", "row_count": 2, "total_amount": "20.00"},
        {"category": "tools", "row_count": 1, "total_amount": "10.00"},
    ],
}


class CsvReportTests(SimpleTestCase):
    def test_hand_calculated_example_and_raw_input_hash(self):
        parsed = parse_csv(VALID_CSV)
        self.assertEqual(build_content(parsed), EXPECTED_CONTENT)
        self.assertEqual(parsed.input_sha256, hashlib.sha256(VALID_CSV).hexdigest())

    def test_bom_reordered_headers_quotes_crlf_and_whitespace(self):
        raw = '\ufeffamount, category ,record_id\r\n0.1,"a,b", r1 \r\n\r\n0.2,"a,b",r2\r\n'.encode()
        content = build_content(parse_csv(raw))
        self.assertEqual(content["total_amount"], "0.30")
        self.assertEqual(
            content["categories"], [{"category": "a,b", "row_count": 2, "total_amount": "0.30"}]
        )

    def test_integer_arithmetic_is_independent_of_decimal_context(self):
        raw = b"record_id,category,amount\na,x,9999999999.99\nb,x,0.01\n"
        with localcontext() as context:
            context.prec = 2
            self.assertEqual(build_content(parse_csv(raw))["total_amount"], "10000000000.00")

    def test_maximum_rows_preserve_exact_sum(self):
        raw = b"record_id,category,amount\n" + b"".join(
            f"r{i},x,9999999999.99\n".encode() for i in range(10_000)
        )
        self.assertEqual(build_content(parse_csv(raw))["total_amount"], "99999999999900.00")

    def test_categories_use_exact_case_and_codepoint_sorting(self):
        raw = "record_id,category,amount\na,z,0\nb,A,1\nc,الف,2\n".encode()
        self.assertEqual(
            [v["category"] for v in build_content(parse_csv(raw))["categories"]], ["A", "z", "الف"]
        )

    def test_invalid_inputs_have_structured_redacted_errors(self):
        cases = [
            (b"", "EMPTY_INPUT"),
            (b"\xff", "INVALID_ENCODING"),
            (b"record_id,category\na,x\n", "MISSING_COLUMN"),
            (b"record_id,amount,amount\na,1,2\n", "DUPLICATE_COLUMN"),
            (b"record_id,category,amount,extra\na,x,1,2\n", "UNEXPECTED_COLUMN"),
            (b"record_id,category,amount\na,x\n", "INVALID_FIELD_COUNT"),
            (b"record_id,category,amount\na,x,1,2\n", "INVALID_FIELD_COUNT"),
            (b"record_id,category,amount\na,x,1\na,x,2\n", "DUPLICATE_RECORD_ID"),
            (b'record_id,category,amount\na,"unclosed,1\n', "INVALID_CSV"),
            (b"record_id,category,amount\na,x\x00,1\n", "INVALID_CSV"),
            (b"record_id,category,amount\n", "EMPTY_INPUT"),
        ]
        for raw, code in cases:
            with self.subTest(code=code), self.assertRaises(CsvValidationError) as raised:
                parse_csv(raw)
            self.assertEqual(raised.exception.issue["code"], code)

    def test_invalid_amounts_and_identifiers_are_not_echoed(self):
        for value in [
            "-1",
            "1e2",
            "NaN",
            "Infinity",
            "1.234",
            "01",
            "+1",
            "10000000000",
            "private-value",
        ]:
            with self.subTest(amount=value), self.assertRaises(CsvValidationError) as raised:
                parse_csv(f"record_id,category,amount\na,x,{value}\n".encode())
            self.assertEqual(raised.exception.issue["field"], "amount")
            self.assertNotIn(value, str(raised.exception.issue))
        with self.assertRaises(CsvValidationError):
            parse_csv(b"record_id,category,amount\n../bad,x,1\n")

    def test_byte_and_row_limits(self):
        with self.assertRaises(CsvValidationError) as raised:
            parse_csv(VALID_CSV, max_bytes=10)
        self.assertEqual(raised.exception.issue["code"], "FILE_TOO_LARGE")
        with self.assertRaises(CsvValidationError) as raised:
            parse_csv(VALID_CSV, max_rows=2)
        self.assertEqual(raised.exception.issue["code"], "TOO_MANY_ROWS")
