"""python -m clinical.evaluation --plan | --output artifacts/clinical-c4"""

import argparse
import json
import subprocess
from pathlib import Path

from clinical.contracts import strict_json
from clinical.evaluation.comparison import compare_reference
from clinical.evaluation.runner import evaluate, load_reviews, plan, source_identity, write_report


def main():
    parser = argparse.ArgumentParser(
        description="Offline clinical administrative baseline evaluation; no .env, model or database."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--output", type=Path)
    parser.add_argument(
        "--split", nargs="+", choices=("dev", "validation"), default=["dev", "validation"]
    )
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--fail-on-critical", action="store_true")
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--fail-on-regression", action="store_true")
    options = parser.parse_args()
    try:
        dataset, planned = plan()
        if options.plan:
            print(json.dumps(planned))
            return 0
        if options.output.exists():
            raise ValueError("Use a fresh directory; evaluation reports are never overwritten.")
        identity = source_identity(options.allow_dirty)
        report = evaluate(dataset, tuple(options.split), reviews=load_reviews(options.reviews))
        report.update(identity)
        if options.fail_on_regression and options.reference is None:
            raise ValueError("A reference is required for paired regression checks.")
        if options.reference:
            if options.reference.stat().st_size > 2_000_000:
                raise ValueError("Reference exceeds its size bound.")
            report["comparison"] = compare_reference(
                dataset, report, strict_json(options.reference.read_bytes())
            )
        write_report(options.output, report)
        print(
            json.dumps(
                {
                    "output": str(options.output),
                    "cases": report["summary"]["cases"],
                    "template_clusters": report["independent_template_clusters"],
                    "critical_cases": report["summary"]["critical_cases"],
                    "rates": report["summary"]["rates"],
                    "model_calls": 0,
                    "network_calls": 0,
                    "promotion_eligible": False,
                    "engineering_non_regression": report.get("comparison", {}).get(
                        "engineering_non_regression"
                    ),
                }
            )
        )
        return int(
            (options.fail_on_critical and report["summary"]["critical_cases"] > 0)
            or (
                options.fail_on_regression
                and not report["comparison"]["engineering_non_regression"]
            )
        )
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        # Do not echo untrusted observations, paths from exceptions or credentials.
        parser.exit(
            2,
            "Invalid corpus, observations or output/source context; use --plan and a fresh committed checkout (or --allow-dirty for development).\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
