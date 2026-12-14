# C1 authored synthetic referral examples

Fifteen examples cover administrative completeness, explicitly unknown metadata and a cross-document patient-reference mismatch in English, Persian, Dutch, German and Japanese. Names, identifiers and document text are fictional. These are contract fixtures, not clinical observations, a clinical-quality benchmark, a held-out dataset or human language-quality validation.

Unknown metadata is represented by JSON null. The checklist compares explicit structured references and administrative fields; it does not extract facts from document text or validate medical content. The examples assert expected issue codes independently of translated messages. Text is untrusted data and has no authority to change policy, merge identities or mark a packet complete.

The local JSON Schema allows only synthetic identifier namespaces, a literal synthetic classification and bounded known fields. These controls cannot detect a person pasting real health information into text while falsely labelling it synthetic. This module must remain a synthetic sandbox; it is not an intake endpoint for patient records.
