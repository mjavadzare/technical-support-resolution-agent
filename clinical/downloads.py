"""One-minute, one-artifact browser capabilities. No token appears in a URL."""

import hashlib
import hmac

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.authentication import BaseAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import AuthenticationFailed

from clinical.contracts import canonical_bytes, input_digest
from clinical.models import PacketExport
from clinical.services import ClinicalPolicyError
from clinical.workflow import export_packet

COOKIE = "clinical-export-download"
SALT = "clinical-export-download-v1"
LIFETIME = 60


def download_path(artifact_id):
    return "/api/clinical/v1/downloads/" + str(artifact_id) + "/"


def authorize_download(response, request, artifact):
    credential_hash = hashlib.sha256(request.auth.key.encode("ascii")).hexdigest()
    response.set_signed_cookie(
        COOKIE,
        str(request.user.pk) + ":" + str(artifact.pk) + ":" + credential_hash,
        salt=SALT,
        max_age=LIFETIME,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="Strict",
        path=download_path(artifact.pk),
    )


class ExportCookieAuthentication(BaseAuthentication):
    def authenticate(self, request):
        try:
            user_id, artifact_id, credential_hash = request.get_signed_cookie(
                COOKIE, salt=SALT, max_age=LIFETIME
            ).split(":")
            if artifact_id != str(request.parser_context["kwargs"]["artifact_id"]):
                raise ValueError
            user = get_user_model().objects.get(pk=user_id, is_active=True)
            token = Token.objects.get(user=user)
            actual = hashlib.sha256(token.key.encode("ascii")).hexdigest()
            if not hmac.compare_digest(credential_hash, actual):
                raise ValueError
        except (
            KeyError,
            ValueError,
            signing.BadSignature,
            get_user_model().DoesNotExist,
            Token.DoesNotExist,
        ):
            raise AuthenticationFailed("Download authorization expired or invalid.") from None
        return user, token

    def authenticate_header(self, request):
        return "ClinicalDownload"


def download_response(user, artifact_id):
    artifact = get_object_or_404(PacketExport, pk=artifact_id, requested_by=user)
    if artifact.body_sha256 != input_digest(artifact.body):
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE")
    try:
        body = artifact.body
        verified, _ = export_packet(
            user,
            artifact.packet_id,
            request_id=str(artifact.request_id),
            expected_version=body["version"],
            input_sha256=body["input_sha256"],
            assessment_sha256=body["assessment"]["assessment_sha256"],
        )
    except (KeyError, TypeError):
        raise ClinicalPolicyError("CLINICAL_PACKET_INTEGRITY_FAILURE") from None
    response = HttpResponse(
        canonical_bytes(
            {
                "export_id": str(verified.pk),
                "packet_id": str(verified.packet_id),
                "body": verified.body,
                "body_sha256": verified.body_sha256,
            }
        ),
        content_type="application/json; charset=utf-8",
    )
    response["Content-Disposition"] = (
        'attachment; filename="synthetic-referral-'
        + str(artifact.packet_id)
        + "-v"
        + str(body["revision"])
        + '.json"'
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
