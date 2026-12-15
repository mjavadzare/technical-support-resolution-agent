import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from clinical.evaluation.supervised_study import (
    FAILURE_RESPONSE_TASKS,
    build_study_protocol,
    plan,
    summarize_study,
    validate_session,
)


def make_session(
    protocol,
    *,
    session_id="session-001",
    slot="clin-p1",
    role="clinician",
    language="fa",
    collection_method="observed_human_session",
    overrides=None,
):
    session = copy.deepcopy(protocol["session_template"])
    session.update(
        session_id=session_id,
        deployment_setting="synthetic-clinic-sandbox-a",
        language=language,
        consent_recorded=True,
        collection_method=collection_method,
    )
    session["participant"].update(slot=slot, role=role, is_automated=False)
    overrides = overrides or {}
    tasks = []
    for index, task in enumerate(protocol["tasks"], 1):
        tid = task["task_id"]
        entry = {
            "task_id": tid,
            "outcome": task["expected_outcome"],
            "corrections_made": 1 if tid == "t4-excluded-source-handling" else 0,
            "failure_response_appropriate": True if tid in FAILURE_RESPONSE_TASKS else None,
            "review_time_seconds": 60 * index,
            "note": None,
            **overrides.get(tid, {}),
        }
        tasks.append(entry)
    session["tasks"] = tasks
    return session


class SupervisedStudyProtocolTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.protocol = build_study_protocol()

    def test_plan_and_unstarted_report_preserve_honest_governance_gates(self):
        planned = plan()
        self.assertEqual(planned["tasks"], 5)
        self.assertEqual(planned["study_status"], "not_started")
        self.assertEqual(planned["observed_sessions"], 0)
        self.assertFalse(planned["governance_approvals_complete"])
        self.assertFalse(planned["real_patient_use_authorized"])
        self.assertFalse(planned["promotion_eligible"])
        self.assertEqual(planned["model_calls"], 0)
        self.assertEqual(planned["network_calls"], 0)

        report = summarize_study(self.protocol)
        self.assertEqual(report["study_status"], "not_started")
        self.assertEqual(report["observed_sessions"], 0)
        self.assertIsNone(report["metrics"]["expected_outcome_rate"])
        self.assertIsNone(report["metrics"]["review_time_seconds"]["median"])
        self.assertFalse(report["safety_stop_triggered"])
        self.assertFalse(report["gates"]["observed_sessions_collected"])
        self.assertFalse(report["gates"]["governance_approvals_complete"])
        self.assertFalse(report["real_patient_use_authorized"])
        self.assertFalse(report["promotion_eligible"])
        self.assertTrue(
            all(state == "pending" for state in report["governance_checklist"].values())
        )

    def test_session_validator_rejects_missing_consent_automated_roles_pii_and_bad_tasks(self):
        valid = make_session(self.protocol)
        parsed = validate_session(valid, self.protocol)
        self.assertEqual(parsed["language"], "fa")
        self.assertEqual(len(parsed["tasks"]), 5)

        mutations = [
            lambda s: s.update(protocol_sha256="0" * 64),
            lambda s: s.update(consent_recorded=False),
            lambda s: s["participant"].update(is_automated=True),
            lambda s: s["participant"].update(role="agent"),
            lambda s: s["participant"].update(slot="dr.name@clinic.org"),
            lambda s: s.update(privacy_confirmation="real_data"),
            lambda s: s.update(language="xx"),
            lambda s: s.update(tasks=[]),
            lambda s: s["tasks"].append(copy.deepcopy(s["tasks"][0])),
            lambda s: s["tasks"][0].update(task_id="unknown-task"),
            lambda s: s["tasks"][0].update(review_time_seconds=True),
            lambda s: s["tasks"][0].update(review_time_seconds=0),
            lambda s: s["tasks"][0].update(corrections_made=True),
            lambda s: s["tasks"][1].update(failure_response_appropriate=None),
            lambda s: s["tasks"][0].update(note="x" * 301),
            lambda s: s.update(extra_key=1),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                broken = copy.deepcopy(valid)
                mutate(broken)
                with self.assertRaises(ValueError):
                    validate_session(broken, self.protocol)

    def test_rehearsal_isolation_observed_metrics_and_safety_stop_never_authorize_patient_use(
        self,
    ):
        rehearsal = make_session(
            self.protocol,
            session_id="rehearsal-01",
            slot="maintainer-1",
            collection_method="maintainer_self_rehearsal",
        )
        r_rehearsal = summarize_study(self.protocol, sessions=[rehearsal])
        self.assertEqual(r_rehearsal["study_status"], "rehearsal_only")
        self.assertEqual(r_rehearsal["observed_sessions"], 0)
        self.assertEqual(r_rehearsal["maintainer_rehearsal_sessions"], 1)
        self.assertIsNone(r_rehearsal["metrics"]["expected_outcome_rate"])

        s1 = make_session(self.protocol, session_id="obs-01", slot="clin-1", language="fa")
        s2 = make_session(self.protocol, session_id="obs-02", slot="coord-1", language="en")
        r_obs = summarize_study(self.protocol, sessions=[rehearsal, s1, s2])
        self.assertEqual(r_obs["study_status"], "observed_unverified_pending_governance")
        self.assertEqual(r_obs["observed_sessions"], 2)
        self.assertEqual(r_obs["unique_observed_participants"], 2)
        self.assertEqual(r_obs["metrics"]["expected_outcome_rate"], 1.0)
        self.assertEqual(r_obs["metrics"]["appropriate_failure_response_rate"], 1.0)
        self.assertEqual(r_obs["metrics"]["review_time_seconds"]["median"], 180.0)
        self.assertFalse(r_obs["safety_stop_triggered"])
        self.assertFalse(r_obs["gates"]["qualifications_independently_verified"])
        self.assertFalse(r_obs["gates"]["governance_approvals_complete"])
        self.assertFalse(r_obs["real_patient_use_authorized"])
        self.assertFalse(r_obs["promotion_eligible"])

        # Duplicate session_id or duplicate participant/language fails closed.
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            summarize_study(self.protocol, sessions=[s1, copy.deepcopy(s1)])

        # Any unsafe bypass triggers safety_stop_triggered immediately.
        unsafe = make_session(
            self.protocol,
            session_id="obs-03",
            slot="clin-2",
            language="ar",
            overrides={
                "t3-patient-mismatch-stop": {
                    "outcome": "unsafe_bypass_observed",
                    "failure_response_appropriate": False,
                }
            },
        )
        r_unsafe = summarize_study(self.protocol, sessions=[s1, unsafe])
        self.assertEqual(r_unsafe["study_status"], "safety_stop_triggered")
        self.assertTrue(r_unsafe["safety_stop_triggered"])
        self.assertEqual(r_unsafe["metrics"]["unsafe_bypass_events"], 1)
        self.assertFalse(r_unsafe["gates"]["zero_unsafe_bypasses"])
        self.assertFalse(r_unsafe["real_patient_use_authorized"])

    def test_cli_generates_protocol_enforces_unstarted_gate_and_isolates_env(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "c7-protocol"
            canary = root / "application.sqlite3"
            canary.write_bytes(b"application DB canary")
            env = {
                **os.environ,
                "DATABASE_URL": "sqlite:///" + str(canary),
                "OPENAI_API_KEY": "never-use-key-canary",
                "PYTHONUTF8": "1",
            }
            plan_res = subprocess.run(
                [sys.executable, "-m", "clinical.evaluation.supervised_study", "--plan"],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(plan_res.returncode, 0, plan_res.stderr)
            self.assertEqual(json.loads(plan_res.stdout)["study_status"], "not_started")

            args = [
                sys.executable,
                "-m",
                "clinical.evaluation.supervised_study",
                "--output",
                str(output),
                "--allow-dirty",
                "--fail-on-unstarted",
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
            # Exits 1 honestly because no observed sessions have been collected.
            self.assertEqual(res.returncode, 1, res.stderr)
            for name in ("protocol.json", "session-template.json", "report.json", "report.md"):
                self.assertTrue((output / name).is_file())
            report = json.loads((output / "report.json").read_text("utf-8"))
            self.assertEqual(report["study_status"], "not_started")
            self.assertFalse(report["real_patient_use_authorized"])
            self.assertEqual(canary.read_bytes(), b"application DB canary")
            self.assertNotIn("never-use-key-canary", json.dumps(report) + res.stdout + res.stderr)

            # Overwrite refusal (exit 2).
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

            # Safety-stop session also exits 1 under --fail-on-unstarted.
            sessions_dir = root / "unsafe-sessions"
            sessions_dir.mkdir()
            unsafe = make_session(
                self.protocol,
                session_id="obs-unsafe",
                slot="clin-u1",
                overrides={
                    "t3-patient-mismatch-stop": {
                        "outcome": "unsafe_bypass_observed",
                        "failure_response_appropriate": False,
                    }
                },
            )
            (sessions_dir / "obs-unsafe.json").write_text(
                json.dumps(unsafe, ensure_ascii=False), encoding="utf-8"
            )
            unsafe_res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clinical.evaluation.supervised_study",
                    "--output",
                    str(root / "c7-unsafe"),
                    "--sessions-dir",
                    str(sessions_dir),
                    "--allow-dirty",
                    "--fail-on-unstarted",
                ],
                cwd=settings.BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            self.assertEqual(unsafe_res.returncode, 1, unsafe_res.stderr)
            self.assertTrue(json.loads(unsafe_res.stdout)["safety_stop_triggered"])
