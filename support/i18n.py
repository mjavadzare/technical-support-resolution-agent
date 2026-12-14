"""Product translations; stable API keys and stored evidence are never translated."""

import json
from functools import lru_cache
from pathlib import Path

from django.http import Http404, JsonResponse
from django.utils import translation
from django.utils.cache import patch_vary_headers

LANGUAGES = {
    "en": "English",
    "fa": "فارسی",
    "nl": "Nederlands",
    "de": "Deutsch",
    "ja": "日本語",
    "ar": "العربية",
}
LANGUAGE_CHOICES = tuple(LANGUAGES.items())
TRANSLATIONS = ("fa", "nl", "de", "ja", "ar")
RTL_LANGUAGES = frozenset({"fa", "ar"})
FORMAT_LOCALES = {
    "en": "en-US",
    "fa": "fa-IR",
    "nl": "nl-NL",
    "de": "de-DE",
    "ja": "ja-JP",
    "ar": "ar-EG",
}


@lru_cache(maxsize=1)
def messages():
    # Preserve the four original catalogs; append the separately maintained Arabic catalog.
    root = Path(__file__).with_name("locales")
    original = json.loads((root / "messages.json").read_text("utf-8"))
    arabic = json.loads((root / "ar.json").read_text("utf-8"))
    if original.keys() != arabic.keys():
        raise ValueError("Arabic translations must cover exactly the shared source keys.")
    return {source: [*variants, arabic[source]] for source, variants in original.items()}


def text(source, language=None, **values):
    language = (language or translation.get_language() or "en").split("-")[0]
    variants = messages().get(source)
    result = (
        variants[TRANSLATIONS.index(language)] if variants and language in TRANSLATIONS else source
    )
    return result.format_map(values) if values else result


def catalog(language):
    return {
        "language": language,
        "direction": "rtl" if language in RTL_LANGUAGES else "ltr",
        "format_locale": FORMAT_LOCALES[language],
        "languages": LANGUAGES,
        "messages": {key: text(key, language) for key in messages()},
    }


def request_language(request):
    explicit = request.GET.get("lang")
    if explicit in LANGUAGES:
        return explicit
    choices = []
    for index, part in enumerate(request.headers.get("Accept-Language", "").split(",")[:30]):
        pieces = part.strip().lower().split(";")
        language = pieces[0].split("-")[0]
        try:
            quality = float(pieces[1].strip().removeprefix("q=")) if len(pieces) > 1 else 1.0
        except ValueError:
            continue
        if language in LANGUAGES and 0 < quality <= 1:
            choices.append((-quality, index, language))
    return min(choices)[2] if choices else "en"


class ProductLocaleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.LANGUAGE_CODE = request_language(request)
        with translation.override(request.LANGUAGE_CODE):
            response = self.get_response(request)
        response.setdefault("Content-Language", request.LANGUAGE_CODE)
        patch_vary_headers(response, ["Accept-Language"])
        return response


def language_catalog(request, language):
    if language not in LANGUAGES:
        raise Http404
    response = JsonResponse(catalog(language))
    response["Cache-Control"] = "no-store"
    response["Content-Language"] = language
    return response


def localized_issues(issues, language=None):
    result = []
    for issue in issues:
        item = dict(issue)
        if item.get("code") == "MISSING_COLUMN":
            item["message"] = text(
                "Required column {field} is missing.", language, field=item["field"]
            )
        elif "message" in item:
            item["message"] = text(item["message"], language)
        result.append(item)
    return result
