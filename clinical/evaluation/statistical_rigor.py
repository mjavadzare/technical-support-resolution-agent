"""Statistical inference, proper calibration scoring and Conformal Risk Control (CRC).

Pure-Python mathematical utilities for evaluation-only clinical extraction studies:
- Exact paired cluster randomization test enumerating all 2^G sign-flips (for G <= 16)
  to avoid small-cluster percentile-bootstrap under-coverage.
- Crossed template x language (T x L) stratified diagnostics.
- Proper scoring rules (Brier score, clipped NLL) and Expected Calibration Error (ECE)
  with explicit constant-confidence degeneracy detection.
- Cluster-stratified Split Conformal Risk Control (Angelopoulos et al., ICLR 2024)
  providing finite-sample distribution-free risk bounds on bounded per-case loss
  without leaking translations of the same template across calibration and test splits.
"""

import math
import random
from collections import defaultdict

CRC_ALPHAS = (0.05, 0.10, 0.15, 0.20)
EPS = 1e-6


def _exact_sign_flip_pvalue(deltas):
    """Exact two-sided paired randomization p-value over all 2^G sign flips (G <= 16)."""
    g_count = len(deltas)
    if g_count == 0:
        return None
    observed = abs(sum(deltas))
    if g_count > 16:
        # Deterministic Monte Carlo fallback only if G > 16 (2^16 = 65,536 is exact & fast).
        rng = random.Random(20261215)  # noqa: S311  # deterministic statistical randomization
        iters = 20_000
        extreme = 0
        for _ in range(iters):
            total = sum(d if rng.getrandbits(1) else -d for d in deltas)
            if abs(total) >= observed - 1e-12:
                extreme += 1
        return {
            "exact": False,
            "permutations": iters,
            "observed_mean_delta": sum(deltas) / g_count,
            "two_sided_p_value": (extreme + 1) / (iters + 1),
            "min_achievable_p_value": 1 / (iters + 1),
        }

    # Exact subset-sum enumeration via iterative doubling: O(2^G) additions, <20ms for G=16.
    sums = [0.0]
    for delta in deltas:
        next_sums = []
        for acc in sums:
            next_sums.append(acc + delta)
            next_sums.append(acc - delta)
        sums = next_sums
    total_perms = 1 << g_count
    extreme = sum(1 for s in sums if abs(s) >= observed - 1e-12)
    return {
        "exact": True,
        "permutations": total_perms,
        "observed_mean_delta": sum(deltas) / g_count,
        "two_sided_p_value": extreme / total_perms,
        "min_achievable_p_value": 2.0 / total_perms,
    }


def exact_cluster_permutation_test(baseline_records, model_records):
    """Exact paired cluster randomization across templates plus T x L crossed summary."""
    by_template = defaultdict(list)
    by_language = defaultdict(list)
    for base, cand in zip(baseline_records, model_records, strict=True):
        by_template[base["template_id"]].append((base, cand))
        by_language[base["language"]].append((base, cand))

    templates = sorted(by_template)
    languages = sorted(by_language)
    recall_deltas = []
    critical_deltas = []
    supported_deltas = []

    for tid in templates:
        pairs = by_template[tid]
        known = sum(b["counts"]["known_fields"] for b, _ in pairs)
        b_sup = sum(b["counts"]["correct_supported"] for b, _ in pairs)
        c_sup = sum(c["counts"]["correct_supported"] for _, c in pairs)
        b_crit = sum(int(b["critical_failure"]) for b, _ in pairs)
        c_crit = sum(int(c["critical_failure"]) for _, c in pairs)
        supported_deltas.append(float(c_sup - b_sup))
        critical_deltas.append((c_crit - b_crit) / len(pairs))
        if known > 0:
            recall_deltas.append((c_sup - b_sup) / known)

    lang_breakdown = {}
    lang_recalls = []
    lang_crit_rates = []
    for lang in languages:
        pairs = by_language[lang]
        known = sum(b["counts"]["known_fields"] for b, _ in pairs)
        b_sup = sum(b["counts"]["correct_supported"] for b, _ in pairs)
        c_sup = sum(c["counts"]["correct_supported"] for _, c in pairs)
        b_crit = sum(int(b["critical_failure"]) for b, _ in pairs)
        c_crit = sum(int(c["critical_failure"]) for _, c in pairs)
        m_rec = c_sup / known if known else None
        m_crit = c_crit / len(pairs)
        if m_rec is not None:
            lang_recalls.append(m_rec)
        lang_crit_rates.append(m_crit)
        lang_breakdown[lang] = {
            "cases": len(pairs),
            "baseline_critical": b_crit,
            "model_critical": c_crit,
            "baseline_recall": b_sup / known if known else None,
            "model_recall": m_rec,
            "supported_delta": c_sup - b_sup,
        }

    return {
        "design": f"crossed_{len(templates)}x{len(languages)}_templates_by_languages",
        "template_clusters": len(templates),
        "languages_count": len(languages),
        "recall_delta_test": _exact_sign_flip_pvalue(recall_deltas),
        "critical_case_rate_delta_test": _exact_sign_flip_pvalue(critical_deltas),
        "supported_fields_delta_test": _exact_sign_flip_pvalue(supported_deltas),
        "language_asymmetry": {
            "model_recall_range": (
                max(lang_recalls) - min(lang_recalls) if len(lang_recalls) >= 2 else None
            ),
            "model_critical_rate_range": (
                max(lang_crit_rates) - min(lang_crit_rates) if len(lang_crit_rates) >= 2 else None
            ),
            "by_language": lang_breakdown,
        },
        "interpretation": (
            "Exact finite-population paired randomization across authored synthetic templates; "
            "does not imply external clinical population generalization."
        ),
    }


def calibration_metrics(observations, *, score_key="confidence", bins=5):
    """Proper scoring rules (Brier, NLL) and ECE over accepted proposals with degeneracy check."""
    scored = [
        (float(obs[score_key]), 1.0 if obs["correct_supported"] else 0.0)
        for obs in observations
        if obs.get("suggested") and obs.get(score_key) is not None
    ]
    n = len(scored)
    if n == 0:
        return {
            "score_key": score_key,
            "evaluated_proposals": 0,
            "brier_score": None,
            "nll": None,
            "ece": None,
            "mean_score": None,
            "score_std": None,
            "degenerate_constant_confidence": True,
        }

    probs = [min(1.0, max(0.0, p)) for p, _ in scored]
    labels = [y for _, y in scored]
    mean_p = sum(probs) / n
    var_p = sum((p - mean_p) ** 2 for p in probs) / n
    std_p = math.sqrt(var_p)

    brier = sum((p - y) ** 2 for p, y in zip(probs, labels, strict=True)) / n
    nll = (
        -sum(
            y * math.log(max(EPS, min(1.0 - EPS, p)))
            + (1.0 - y) * math.log(max(EPS, min(1.0 - EPS, 1.0 - p)))
            for p, y in zip(probs, labels, strict=True)
        )
        / n
    )

    ece = 0.0
    for b in range(bins):
        lo = b / bins
        hi = (b + 1) / bins
        bucket = [
            (p, y)
            for p, y in zip(probs, labels, strict=True)
            if (lo <= p <= hi if b == bins - 1 else lo <= p < hi)
        ]
        if not bucket:
            continue
        avg_conf = sum(p for p, _ in bucket) / len(bucket)
        avg_acc = sum(y for _, y in bucket) / len(bucket)
        ece += (len(bucket) / n) * abs(avg_acc - avg_conf)

    return {
        "score_key": score_key,
        "evaluated_proposals": n,
        "brier_score": brier,
        "nll": nll,
        "ece": ece,
        "mean_score": mean_p,
        "score_std": std_p,
        "degenerate_constant_confidence": std_p < 1e-6,
    }


def _case_unsupported_loss(case_obs, threshold, *, score_key):
    """Bounded per-case loss L_i(lambda) in [0, 1]: unsupported accepted fields / total fields."""
    if not case_obs:
        return 0.0
    unsupported = sum(
        1
        for obs in case_obs
        if obs.get("suggested")
        and obs.get(score_key) is not None
        and float(obs[score_key]) >= threshold
        and not obs["correct_supported"]
    )
    return unsupported / len(case_obs)


def _case_coverage(case_obs, threshold, *, score_key):
    if not case_obs:
        return 0.0
    accepted = sum(
        1
        for obs in case_obs
        if obs.get("suggested")
        and obs.get(score_key) is not None
        and float(obs[score_key]) >= threshold
    )
    return accepted / len(case_obs)


def conformal_risk_control(
    case_observations,
    *,
    score_key="confidence",
    alphas=CRC_ALPHAS,
    seed=20261215,
):
    """Cluster-stratified Split Conformal Risk Control (Angelopoulos et al., ICLR 2024).

    Splits template clusters 50/50 into calibration and evaluation partitions so all six
    translations of a template remain on one side (zero cross-language template leakage).
    For each target risk alpha, selects the smallest threshold lambda such that the
    finite-sample CRC upper bound R_hat^+(lambda) = (n/(n+1)) * R_hat_n(lambda) + 1/(n+1) <= alpha,
    with B=1 bound on per-case unsupported-assertion loss L_i(lambda) in [0, 1].
    """
    by_template = defaultdict(list)
    for case_id, template_id, obs_list in case_observations:
        by_template[template_id].append((case_id, obs_list))

    templates = sorted(by_template)
    if len(templates) < 2:
        return None

    shuffled = list(templates)
    random.Random(seed).shuffle(shuffled)  # noqa: S311  # deterministic split randomization
    split_idx = len(shuffled) // 2
    cal_templates = sorted(shuffled[:split_idx])
    eval_templates = sorted(shuffled[split_idx:])

    cal_cases = [obs for tid in cal_templates for _, obs in by_template[tid]]
    eval_cases = [obs for tid in eval_templates for _, obs in by_template[tid]]
    n_cal = len(cal_cases)

    # Candidate threshold grid: 0.0, all distinct calibration scores, plus 1.000001 (full abstention).
    raw_scores = {
        float(obs[score_key])
        for case_obs in cal_cases
        for obs in case_obs
        if obs.get("suggested") and obs.get(score_key) is not None
    }
    grid = sorted({0.0, *raw_scores, 1.000001})

    min_attainable_bound = 1.0 / (n_cal + 1)
    by_alpha = []
    for alpha in alphas:
        chosen_lambda = None
        chosen_cal_risk = None
        chosen_cal_bound = None
        for lam in grid:
            cal_risk = (
                sum(_case_unsupported_loss(c, lam, score_key=score_key) for c in cal_cases) / n_cal
            )
            crc_bound = (n_cal / (n_cal + 1)) * cal_risk + (1.0 / (n_cal + 1))
            if crc_bound <= alpha + 1e-12:
                chosen_lambda = lam
                chosen_cal_risk = cal_risk
                chosen_cal_bound = crc_bound
                break

        if chosen_lambda is None:
            # Sample size n_cal too small for this alpha (1 / (n_cal + 1) > alpha): abstain fail-closed.
            eval_risk = 0.0
            eval_cov = 0.0
            feasible = False
        else:
            eval_risk = sum(
                _case_unsupported_loss(c, chosen_lambda, score_key=score_key) for c in eval_cases
            ) / len(eval_cases)
            eval_cov = sum(
                _case_coverage(c, chosen_lambda, score_key=score_key) for c in eval_cases
            ) / len(eval_cases)
            feasible = True

        by_alpha.append(
            {
                "alpha": alpha,
                "feasible_at_n_cal": feasible,
                "selected_threshold": (
                    None
                    if chosen_lambda is None
                    else ("abstain_all" if chosen_lambda > 1.0 else chosen_lambda)
                ),
                "calibration_empirical_risk": chosen_cal_risk,
                "calibration_crc_upper_bound": chosen_cal_bound,
                "heldout_eval_risk": eval_risk,
                "heldout_eval_coverage": eval_cov,
                "heldout_within_alpha": eval_risk <= alpha + 1e-12,
            }
        )

    return {
        "method": "split_conformal_risk_control_template_stratified",
        "score_key": score_key,
        "seed": seed,
        "calibration_templates": cal_templates,
        "eval_templates": eval_templates,
        "calibration_cases": n_cal,
        "eval_cases": len(eval_cases),
        "min_attainable_crc_bound": min_attainable_bound,
        "loss_definition": "unsupported_accepted_fields_per_case / 4 in [0, 1]",
        "results_by_alpha": by_alpha,
    }
