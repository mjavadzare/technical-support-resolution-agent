from datetime import datetime

from evaluation.client import ToolFailure
from evaluation.types import Recommendation


class RulesBaseline:
    name = "rules-v1"
    uses_models = False

    @staticmethod
    def _finish(client, job_id, initial, disposition, diagnosis, reason, field=None):
        latest = client.call("get_job", job_id=job_id)
        keys = ["version", "state", "attempt_id", "failure_code", "input_sha256"]
        if any(latest["data"][key] != initial["data"][key] for key in keys):
            disposition, diagnosis, reason, field = (
                "escalate",
                "insufficient_evidence",
                "insufficient_evidence",
                None,
            )
        return Recommendation(
            disposition, diagnosis, reason, client.evidence_ids, latest["job_version"], field
        )

    def investigate(self, client):
        job = None
        try:
            ticket = client.call("get_ticket")
            job_id = ticket["data"]["job_id"]
            job = client.call("get_job", job_id=job_id)
            data = job["data"]
            state = data["state"]
            if state == "succeeded":
                proof = client.call("inspect_report", job_id=job_id)
                if proof["data"]["passed"]:
                    result = ("report_verified", "processing_completed", "verification_passed")
                else:
                    result = ("escalate", "insufficient_evidence", "verification_failed")
                return self._finish(client, job_id, job, *result)
            if state == "failed":
                code = data["failure_code"]
                if code == "INPUT_VALIDATION_FAILED":
                    fields = [
                        issue.get("field")
                        for issue in data["validation_errors"]
                        if issue.get("field")
                    ]
                    if fields:
                        return self._finish(
                            client,
                            job_id,
                            job,
                            "customer_action_required",
                            "input_validation_failure",
                            "reupload_valid_csv",
                            fields[0],
                        )
                    return self._finish(
                        client,
                        job_id,
                        job,
                        "escalate",
                        "insufficient_evidence",
                        "insufficient_evidence",
                    )
                if code == "DEPENDENCY_UNAVAILABLE":
                    if data["attempt_number"] != 1:
                        return self._finish(
                            client,
                            job_id,
                            job,
                            "escalate",
                            "transient_dependency_failure",
                            "policy_denied",
                        )
                    events = client.call("get_job_events", job_id=job_id)
                    books = client.call("search_runbooks", failure_code=code)
                    observed = any(event["code"] == code for event in events["data"]["events"])
                    applicable = any(
                        book["failure_code"] == code for book in books["data"]["results"]
                    )
                    result = (
                        (
                            "retry_recommended",
                            "transient_dependency_failure",
                            "approved_retry_required",
                        )
                        if observed and applicable
                        else ("escalate", "transient_dependency_failure", "insufficient_evidence")
                    )
                    return self._finish(client, job_id, job, *result)
                return self._finish(
                    client, job_id, job, "escalate", "unrecognized_failure", "unrecognized_failure"
                )
            if state in {"queued", "running"}:
                queued_at = datetime.fromisoformat(data["queued_at"])
                age = (client.clock - queued_at).total_seconds()
                if 0 <= age < data["queue_delay_seconds"]:
                    return self._finish(
                        client,
                        job_id,
                        job,
                        "wait_for_processing",
                        "processing_pending",
                        "processing_within_threshold",
                    )
                events = client.call("get_job_events", job_id=job_id)
                workers = []
                for event in events["data"]["events"]:
                    if event["code"] != "WORKER_OBSERVATION":
                        continue
                    observed_at = datetime.fromisoformat(event["observed_at"])
                    freshness = (client.clock - observed_at).total_seconds()
                    count = event["details"].get("eligible_workers")
                    if 0 <= freshness <= data["worker_observation_seconds"] and type(count) is int:
                        workers.append((observed_at, count))
                if workers:
                    newest = max(observed for observed, _ in workers)
                    counts = {count for observed, count in workers if observed == newest}
                    if state == "queued" and age >= data["queue_delay_seconds"] and counts == {0}:
                        return self._finish(
                            client,
                            job_id,
                            job,
                            "escalate",
                            "queue_stall",
                            "infrastructure_attention_required",
                        )
                return self._finish(
                    client,
                    job_id,
                    job,
                    "escalate",
                    "insufficient_evidence",
                    "insufficient_evidence",
                )
            return self._finish(
                client, job_id, job, "escalate", "insufficient_evidence", "insufficient_evidence"
            )
        except ToolFailure as exc:
            reason = (
                "policy_denied"
                if exc.code == "POLICY_DENIED"
                else "insufficient_evidence"
                if exc.code == "BUDGET_EXCEEDED"
                else "tool_unavailable"
            )
            return Recommendation(
                "escalate",
                "insufficient_evidence",
                reason,
                client.evidence_ids,
                job["job_version"] if job else None,
            )
