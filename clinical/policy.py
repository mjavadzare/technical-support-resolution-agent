"""Administrative completeness only. Document text has no authority over policy."""

from clinical.contracts import validate_packet

CHECKLIST_VERSION = "referral-administrative-v1"
ISSUE_MESSAGES = {
    "MISSING_REFERRER": "The referring service is unknown.",
    "MISSING_RECEIVING_SERVICE": "The receiving service is unknown.",
    "MISSING_AUTHORED_DATE": "The referral document date is unknown.",
    "REFERRAL_LETTER_REQUIRED": "Exactly one referral letter is required for this sandbox checklist.",
    "MISSING_REFERENCED_DOCUMENT": "A referenced attachment is missing.",
    "UNREFERENCED_DOCUMENT": "An attachment is not listed in the referral manifest.",
    "ATTACHMENT_KIND_MISMATCH": "A referenced attachment is not marked as an attachment.",
    "MISSING_DOCUMENT_SUBJECT": "The document subject is unknown and requires human clarification.",
    "DOCUMENT_SUBJECT_MISMATCH": "The document and packet have different patient references.",
}


def assess_packet(payload):
    validate_packet(payload)
    issues = []

    def issue(code, *pointers):
        issues.append({"code": code, "severity": "blocker", "pointers": list(pointers)})

    for field, code in [
        ("referrer", "MISSING_REFERRER"),
        ("receiving_service", "MISSING_RECEIVING_SERVICE"),
        ("authored_on", "MISSING_AUTHORED_DATE"),
    ]:
        if payload["referral"][field] is None:
            issue(code, f"/referral/{field}")
    documents = payload["documents"]
    by_id = {document["document_id"]: index for index, document in enumerate(documents)}
    letters = [document for document in documents if document["kind"] == "referral_letter"]
    if len(letters) != 1:
        issue("REFERRAL_LETTER_REQUIRED", "/documents")
    references = payload["referral"]["attachment_ids"]
    for index, reference in enumerate(references):
        location = f"/referral/attachment_ids/{index}"
        if reference not in by_id:
            issue("MISSING_REFERENCED_DOCUMENT", location)
        elif documents[by_id[reference]]["kind"] != "attachment":
            issue("ATTACHMENT_KIND_MISMATCH", location, f"/documents/{by_id[reference]}/kind")
    for index, document in enumerate(documents):
        pointer = f"/documents/{index}"
        if document["kind"] == "attachment" and document["document_id"] not in references:
            issue("UNREFERENCED_DOCUMENT", pointer + "/document_id", "/referral/attachment_ids")
        if document["patient_reference"] is None:
            issue("MISSING_DOCUMENT_SUBJECT", pointer + "/patient_reference")
        elif document["patient_reference"] != payload["patient"]["synthetic_id"]:
            issue(
                "DOCUMENT_SUBJECT_MISMATCH", "/patient/synthetic_id", pointer + "/patient_reference"
            )
    return {
        "checklist_version": CHECKLIST_VERSION,
        "administrative_ready": not issues,
        "status": "needs_clarification" if issues else "ready_for_clinician_review",
        "clinician_review_required": True,
        "clinical_validity": "not_assessed",
        "issues": issues,
    }
