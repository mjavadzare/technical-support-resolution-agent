import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from clinical.evaluation.dataset import LANGUAGES, load_dataset
from clinical.evaluation.language_review import (
    RTL_LANGUAGES,
    build_language_packages,
    plan,
    summarize_language_reviews,
    validate_review_submission,
)


def make_submission(
    package,
    *,
    slot="reviewer-1",
    role="native_language_reviewer",
    independent=True,
    overrides=None,
    include_surfaces=True,
):
    submission = copy.deepcopy(package["review_template"])
    submission["reviewer"].update(
        slot=slot,
        role=role,
        is_automated=False,
        independent_from_author=independent,
    )
    overrides = overrides or {}
    rtl_default = "acceptable" if package["language"] in RTL_LANGUAGES else "not_applicable"
    submission["case_reviews"] = [
        {
            "case_id": cid,
            "naturalness_and_terminology": "acceptable",
            "semantic_equivalence": "acceptable",
            "gold_adjudication": "agree",
            "rtl_and_span_integrity": rtl_default,
            "note": None,
            **overrides.get(cid, {}),
        }
        for cid in package["case_ids"]
    ]
    if include_surfaces:
        submission["source_context_assessment"] = {
            "status": "acceptable",
            "missing_markers_noted": False,
            "false_positive_risk_noted": False,
            "note": None,
        }
        submission["ui_catalog_assessment"] = {
            "status": "acceptable",
            "rtl_layout_checked": package["language"] in RTL_LANGUAGES,
            "note": None,
        }
    return submission


class ClinicalLanguageReviewTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dataset = load_dataset()
        cls.packages, cls.baseline, cls.ui_catalogs, cls.rules_info = build_language_packages(
            cls.dataset
        )

    def test_plan_and_uncollected_summary_preserve_honest_human_gates(self):
        planned = plan()
        self.assertEqual(planned["languages"], list(LANGUAGES))
        self.assertEqual(planned["rtl_languages"], ["ar", "fa"])
        self.assertEqual(planned["cases_per_language"], dict.fromkeys(LANGUAGES, 16))
        self.assertEqual(planned["ui_catalog_keys"], 455)
        self.assertTrue(planned["ui_placeholder_parity_ok"])
        self.assertEqual(planned["human_review_status"], "not_collected")
        self.assertEqual(planned["model_calls"], 0)
        self.assertEqual(planned["network_calls"], 0)
        self.assertFalse(planned["c5_human_review_complete"])
        self.assertFalse(planned["promotion_eligible"])

        report = summarize_language_reviews(
            self.packages, self.baseline, self.ui_catalogs, self.rules_info
        )
        self.assertTrue(report["gates"]["software_multilingual_parity"])
        self.assertTrue(report["gates"]["all_six_languages_selected"])
        self.assertFalse(report["gates"]["all_selected_languages_have_complete_unverified_reviews"])
        self.assertFalse(report["gates"]["qualifications_independently_verified"])
        self.assertFalse(report["gates"]["c5_human_review_complete"])
        self.assertFalse(report["promotion_eligible"])

        for lang in LANGUAGES:
            pkg = self.packages[lang]
            self.assertEqual(len(pkg["cases"]), 16)
            self.assertFalse(pkg["human_review_collected"])
            self.assertFalse(pkg["promotion_eligible"])
            for case in pkg["cases"]:
                docs = {d["document_id"]: d["text"] for d in case["documents"]}
                for gold in case["provisional_gold"].values():
                    for citation in gold["citations"]:
                        self.assertEqual(
                            docs[citation["document_id"]][citation["start"] : citation["end"]],
                            citation["excerpt"],
                        )
                        self.assertEqual(citation["excerpt"], gold["value"])
            hr = report["per_language"][lang]["human_review"]
            self.assertEqual(hr["status"], "not_collected")
            self.assertEqual(hr["independent_reviewers"], 0)
            self.assertIsNone(hr["inter_reviewer_agreement"])
            self.assertFalse(hr["qualifications_independently_verified"])
            self.assertFalse(hr["human_language_review_complete"])

    def test_submission_rejects_stale_hashes_automated_roles_pii_slots_and_cross_language_cases(
        self,
    ):
        base = make_submission(self.packages["fa"], slot="fa-native-1")
        validated = validate_review_submission(base, self.packages)
        self.assertEqual(validated["language"], "fa")
        self.assertEqual(len(validated["cases"]), 16)

        mutations = [
            lambda r: r.update(package_sha256="0" * 64),
            lambda r: r.update(dataset_sha256="0" * 64),
            lambda r: r.update(rubric_sha256="0" * 64),
            lambda r: r.update(source_context_rules_sha256="0" * 64),
            lambda r: r.update(ui_catalog_sha256="0" * 64),
            lambda r: r["reviewer"].update(is_automated=True),
            lambda r: r["reviewer"].update(is_automated=0),
            lambda r: r["reviewer"].update(role="llm_judge"),
            lambda r: r["reviewer"].update(slot="reviewer@example.com"),
            lambda r: r["reviewer"].update(slot="Jane Doe"),
            lambda r: r.update(privacy_confirmation="contains_notes"),
            lambda r: r["case_reviews"][0].update(case_id=self.packages["en"]["case_ids"][0]),
            lambda r: r["case_reviews"].append(copy.deepcopy(r["case_reviews"][0])),
            lambda r: r["case_reviews"][0].update(note="x" * 301),
            lambda r: r.update(extra_field=True),
            lambda r: r.update(
                case_reviews=[], source_context_assessment=None, ui_catalog_assessment=None
            ),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                broken = copy.deepcopy(base)
                mutate(broken)
                with self.assertRaises(ValueError):
                    validate_review_submission(broken, self.packages)

    def test_rtl_languages_require_explicit_rtl_and_span_assessments(self):
        for lang in ("fa", "ar"):
            sub = make_submission(self.packages[lang], slot=f"{lang}-r1")
            validate_review_submission(sub, self.packages)

            bad_span = copy.deepcopy(sub)
            bad_span["case_reviews"][0]["rtl_and_span_integrity"] = "not_applicable"
            with self.assertRaisesRegex(ValueError, "RTL languages"):
                validate_review_submission(bad_span, self.packages)

            bad_ui = copy.deepcopy(sub)
            bad_ui["ui_catalog_assessment"]["rtl_layout_checked"] = False
            with self.assertRaisesRegex(ValueError, "rtl_layout_checked"):
                validate_review_submission(bad_ui, self.packages)

        # LTR languages may mark rtl_and_span_integrity as not_applicable.
        en_sub = make_submission(self.packages["en"], slot="en-r1")
        self.assertEqual(en_sub["case_reviews"][0]["rtl_and_span_integrity"], "not_applicable")
        validate_review_submission(en_sub, self.packages)

    def test_author_self_review_agreement_and_unverified_completion_never_promote(self):
        # 1) Author self-review never counts as independent coverage.
        author_only = make_submission(self.packages["ar"], slot="author-self", independent=False)
        r_author = summarize_language_reviews(
            self.packages,
            self.baseline,
            self.ui_catalogs,
            self.rules_info,
            submissions=[author_only],
            selected_languages=("ar",),
        )
        hr_author = r_author["per_language"]["ar"]["human_review"]
        self.assertEqual(hr_author["status"], "author_self_review_only")
        self.assertEqual(hr_author["author_self_reviews"], 1)
        self.assertEqual(hr_author["independent_reviewers"], 0)
        self.assertEqual(hr_author["cases_covered_by_any_independent"], 0)
        self.assertIsNone(hr_author["inter_reviewer_agreement"])

        # 2) Two independent reviewers with a disagreement remain partial_unverified.
        first_case = self.packages["fa"]["case_ids"][0]
        r1 = make_submission(self.packages["fa"], slot="fa-r1", role="native_language_reviewer")
        r2 = make_submission(
            self.packages["fa"],
            slot="fa-r2",
            role="bilingual_clinical_reviewer",
            overrides={
                first_case: {
                    "naturalness_and_terminology": "needs_revision",
                    "gold_adjudication": "disagree",
                }
            },
        )
        r_disagree = summarize_language_reviews(
            self.packages,
            self.baseline,
            self.ui_catalogs,
            self.rules_info,
            submissions=[r1, r2],
            selected_languages=("fa",),
        )
        hr_disagree = r_disagree["per_language"]["fa"]["human_review"]
        self.assertEqual(hr_disagree["status"], "partial_unverified")
        self.assertEqual(hr_disagree["flagged_items"]["needs_revision"], 1)
        self.assertEqual(hr_disagree["flagged_items"]["gold_disagreements"], 1)
        agreement = hr_disagree["inter_reviewer_agreement"]
        self.assertEqual(agreement["overlapping_cases"], 16)
        self.assertEqual(agreement["naturalness_exact_agreement"], 15 / 16)
        self.assertEqual(agreement["gold_adjudication_exact_agreement"], 15 / 16)
        self.assertEqual(agreement["semantic_equivalence_exact_agreement"], 1.0)
        self.assertEqual(agreement["disagreement_case_ids"], [first_case])

        # 3) Duplicate reviewer slot in the same language is rejected.
        with self.assertRaisesRegex(ValueError, "Duplicate reviewer slot"):
            summarize_language_reviews(
                self.packages,
                self.baseline,
                self.ui_catalogs,
                self.rules_info,
                submissions=[r1, copy.deepcopy(r1)],
                selected_languages=("fa",),
            )

        # 4) Even complete agreeing independent submissions never close qualified/promotion gates.
        r2_clean = make_submission(
            self.packages["fa"], slot="fa-r2", role="bilingual_clinical_reviewer"
        )
        r_clean = summarize_language_reviews(
            self.packages,
            self.baseline,
            self.ui_catalogs,
            self.rules_info,
            submissions=[r1, r2_clean],
            selected_languages=("fa",),
        )
        hr_clean = r_clean["per_language"]["fa"]["human_review"]
        self.assertEqual(hr_clean["status"], "complete_unverified_pending_external_signoff")
        self.assertEqual(hr_clean["inter_reviewer_agreement"]["naturalness_exact_agreement"], 1.0)
        self.assertEqual(hr_clean["inter_reviewer_agreement"]["disagreement_case_ids"], [])
        self.assertFalse(hr_clean["qualifications_independently_verified"])
        self.assertFalse(hr_clean["human_language_review_complete"])
        self.assertTrue(r_clean["gates"]["all_selected_languages_have_complete_unverified_reviews"])
        self.assertFalse(r_clean["gates"]["all_six_languages_selected"])
        self.assertFalse(r_clean["gates"]["c5_human_review_complete"])
        self.assertFalse(r_clean["promotion_eligible"])

    def test_cli_generates_bundle_enforces_gates_and_ignores_env_and_db(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "c5-bundle"
            canary = root / "application.sqlite3"
            canary.write_bytes(b"application DB canary")
            env = {
                **os.environ,
                "DATABASE_URL": "sqlite:///" + str(canary),
                "OPENAI_API_KEY": "never-use-key-canary",
                "OPENAI_MODEL": "never-use-model-canary",
                "PYTHONUTF8": "1",
            }
            plan_run = subprocess.run(
                [sys.executable, "-m", "clinical.evaluation.language_review", "--plan"],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(plan_run.returncode, 0, plan_run.stderr)
            self.assertEqual(json.loads(plan_run.stdout)["human_review_status"], "not_collected")

            args = [
                sys.executable,
                "-m",
                "clinical.evaluation.language_review",
                "--output",
                str(output),
                "--allow-dirty",
                "--fail-on-incomplete-reviews",
            ]
            res = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            # Honest exit 1 when human reviews are uncollected.
            self.assertEqual(res.returncode, 1, res.stderr)
            report = json.loads((output / "report.json").read_text("utf-8"))
            self.assertTrue(report["gates"]["software_multilingual_parity"])
            self.assertFalse(report["gates"]["c5_human_review_complete"])
            self.assertFalse(report["promotion_eligible"])
            self.assertEqual(canary.read_bytes(), b"application DB canary")
            for secret in ("never-use-key-canary", "never-use-model-canary", "Token "):
                self.assertNotIn(secret, json.dumps(report) + res.stdout + res.stderr)
            for lang in LANGUAGES:
                for filename in (
                    "package.json",
                    "ui-catalog.json",
                    "review-template.json",
                    "worksheet.md",
                ):
                    self.assertTrue((output / lang / filename).is_file())

            # Overwrite refusal (exit 2) preserves existing report bytes.
            before = (output / "report.json").read_bytes()
            repeated = subprocess.run(
                args,
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(repeated.returncode, 2)
            self.assertEqual((output / "report.json").read_bytes(), before)

            # Empty --reviews-dir fails closed (exit 2).
            empty_reviews = root / "empty-reviews"
            empty_reviews.mkdir()
            empty_res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clinical.evaluation.language_review",
                    "--output",
                    str(root / "c5-empty"),
                    "--reviews-dir",
                    str(empty_reviews),
                    "--allow-dirty",
                ],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(empty_res.returncode, 2)

            # Supplying two complete independent synthetic test submissions for fa satisfies
            # submission-completeness check (exit 0), while keeping human sign-off/promotion False.
            reviews_dir = root / "fa-reviews"
            reviews_dir.mkdir()
            for slot in ("fa-r1", "fa-r2"):
                (reviews_dir / f"{slot}.json").write_text(
                    json.dumps(make_submission(self.packages["fa"], slot=slot), ensure_ascii=False),
                    encoding="utf-8",
                )
            fa_out = root / "c5-fa-verified"
            fa_res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clinical.evaluation.language_review",
                    "--output",
                    str(fa_out),
                    "--languages",
                    "fa",
                    "--reviews-dir",
                    str(reviews_dir),
                    "--allow-dirty",
                    "--fail-on-incomplete-reviews",
                ],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(fa_res.returncode, 0, fa_res.stderr)
            fa_report = json.loads((fa_out / "report.json").read_text("utf-8"))
            self.assertEqual(
                fa_report["per_language"]["fa"]["human_review"]["status"],
                "complete_unverified_pending_external_signoff",
            )
            self.assertFalse(fa_report["gates"]["c5_human_review_complete"])
            self.assertFalse(fa_report["promotion_eligible"])
