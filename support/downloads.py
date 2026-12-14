"""Localized display exports; canonical JSON and verification remain unchanged."""

import csv
import io

from django.http import Http404, HttpResponse
from django.views.decorators.http import require_safe
from rest_framework.response import Response

from support.access import job_for
from support.i18n import LANGUAGES, text
from support.locale_formats import display_decimal, sample_csv
from support.processing import verify_report
from support.views import PrivateAPIView


@require_safe
def sample_download(request, language):
    if language not in LANGUAGES:
        raise Http404
    response = HttpResponse(sample_csv(language), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="corrected-sample-{language}.csv"'
    response["Cache-Control"] = "no-store"
    response["Content-Language"] = language
    return response


def safe_cell(value):
    # Spreadsheet formula protection only affects the display CSV, never stored data.
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value


class LocalizedReportView(PrivateAPIView):
    def get(self, request, job_id):
        job = job_for(request.user, job_id)
        proof = verify_report(job.ticket)
        if not proof.passed:
            return Response(
                {"error": {"code": "REPORT_NOT_VERIFIED", "checks": proof.checks}}, status=409
            )
        language = request.LANGUAGE_CODE
        content = proof.artifact.payload["content"]
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";" if language in {"nl", "de"} else ",")
        writer.writerow([text("Category"), text("Rows"), text("Total amount")])
        for category in content["categories"]:
            writer.writerow(
                [
                    safe_cell(category["category"]),
                    display_decimal(str(category["row_count"]), language),
                    display_decimal(category["total_amount"], language),
                ]
            )
        writer.writerow(
            [
                text("Total"),
                display_decimal(str(content["row_count"]), language),
                display_decimal(content["total_amount"], language),
            ]
        )
        response = HttpResponse(
            output.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8"
        )
        response["Content-Disposition"] = f'attachment; filename="report-{job.pk}-{language}.csv"'
        return response
