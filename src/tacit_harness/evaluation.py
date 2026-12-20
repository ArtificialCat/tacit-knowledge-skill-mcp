"""Paired, versioned evaluation. Scoring keys never enter a model payload."""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from .cases import get_plan, input_key, input_profile
from .discovery import rule_evidence
from .llm import ModelClient
from .skill_draft import render_skill, resolve_skill_identity, unbound_rule_ids
from .store import save_state
from .sufficiency import check_coverage, evaluate_sufficiency, invalidate_replay

PREDICTIONS = {
    "type": "object", "additionalProperties": False, "required": ["predictions"],
    "properties": {"predictions": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "properties": {"case": {"type": "integer"}, "decision": {"type": "string"},
                       "applied_unit_ids": {"type": "array", "items": {"type": "string"}}},
        "required": ["case", "decision"],
    }}},
}
PREDICT = """각 사건을 독립적으로 처리한다. 주어진 스킬과 inputs만 사용한다.
actions 중 하나를 정확히 반환하고 판단할 근거가 부족하면 insufficient_information으로 답한다.
실제로 적용한 규칙 ID만 applied_unit_ids에 나열한다. 사용한 규칙이 없으면 빈 배열이다.
사건마다 case 번호와 decision을 한 번씩 반환한다. JSON만 출력한다."""


def predict(model: ModelClient, document: str, spec: dict, rows: list[dict], task: str,
            traces: list | None = None) -> list:
    results = []
    for start in range(0, len(rows), 32):
        batch = rows[start:start+32]
        payload = {
            "task": task, "skill_document": document, "decision_point": spec["decisionPoint"],
            "actions": spec["actions"],
            "cases": [{"case": i, "inputs": row["inputs"]} for i, row in enumerate(batch)],
        }
        try:
            response = model.complete_json(PREDICT, json.dumps(payload, ensure_ascii=False), PREDICTIONS)
        except (RuntimeError, ValueError):
            if traces is not None:
                traces.extend([None] * len(batch))
            results.extend([None] * len(batch))
            continue
        predictions, applied = {}, {}
        items = response.get("predictions") if isinstance(response, dict) else []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or type(item.get("case")) is not int:
                continue
            i, action = item["case"], item.get("decision")
            valid = action in spec["actions"] or action == "insufficient_information"
            predictions[i] = action if valid and i not in predictions else None
            ids = item.get("applied_unit_ids")
            if predictions[i] and isinstance(ids, list) and all(isinstance(uid, str) for uid in ids):
                applied[i] = set(ids)
        if traces is not None:
            traces.extend(applied.get(i) if predictions.get(i) else None for i in range(len(batch)))
        results.extend(predictions.get(i) for i in range(len(batch)))
    return results


def discovery_predictions(pack, model: ModelClient, draft: str, plan: dict) -> dict:
    spec = plan["decisionSpec"]
    rows = [r for r in pack.evidence if r["inputs"] and r.get(pack.outcome_field) in spec["actions"]]
    predictions = predict(model, draft, spec, rows, "predict_discovery")
    return {r[pack.id_field]: p for r, p in zip(rows, predictions)}


def paired_report(expected: list, baseline: list, enhanced: list, spec: dict) -> dict:
    total = len(expected)
    counts = Counter(expected)

    def metrics(predictions):
        correct = Counter(e for e, p in zip(expected, predictions, strict=True) if e == p)
        approvals = set(spec["approvalActions"])
        negative = [(e, p) for e, p in zip(expected, predictions) if e not in approvals]
        return {
            "matched": sum(correct.values()),
            "agreement": sum(correct.values()) / total if total else None,
            "failures": predictions.count(None),
            "byAction": {a: {"matched": correct[a], "total": counts[a]} for a in spec["actions"]},
            "falseApprovals": ({"count": sum(p in approvals for _, p in negative),
                                "total": len(negative)} if approvals else None),
        }

    cells = Counter((b == e, a == e) for e, b, a in zip(expected, baseline, enhanced, strict=True))
    approvals = set(spec["approvalActions"])
    unsafe = [(b, a) for e, b, a in zip(expected, baseline, enhanced)
              if e not in approvals and b not in approvals and a in approvals]
    improved, regressed = cells[False, True], cells[True, False]
    return {
        "total": total, "baseline": metrics(baseline), "enhanced": metrics(enhanced),
        "newFalseApprovals": len(unsafe),
        "abstentionToFalseApproval": sum(b == "insufficient_information" for b, _ in unsafe),
        "improved": improved, "regressed": regressed, "bothMatched": cells[True, True],
        "bothMissed": cells[False, False],
        "deltaPercentagePoints": round(100 * (improved - regressed) / total, 4) if total else None,
    }


def version_documents(state: dict) -> dict[str, str]:
    name, text = resolve_skill_identity(state, require_confirmed=True)
    approved = [u for u in state["units"] if u["status"] == "approved"]
    sets = {"V0": [], "V1": [u for u in approved if u.get("inferred")], "V2": approved}
    return {version: render_skill(name, text, {**state, "units": units}, require_ready=False)
            for version, units in sets.items()}


def version_predictions(model, documents, spec, rows, traces=None):
    baseline = predict(model, documents["V0"], spec, rows, "compare_baseline")
    # Retain the original two endpoint tasks for existing MCP clients.
    if documents["V1"] == documents["V0"]:
        inferred = baseline
    elif documents["V1"] == documents["V2"]:
        inferred = None
    else:
        inferred = predict(model, documents["V1"], spec, rows, "compare_inferred")
    enhanced = predict(model, documents["V2"], spec, rows, "compare_enhanced", traces)
    return {"V0": baseline, "V1": enhanced if inferred is None else inferred, "V2": enhanced}


def version_report(rows, predictions, spec, documents):
    """Score only after all predictions are frozen. Each input profile has equal
    weight in distinctAgreement, including profiles with divergent expert labels.
    """
    expected = [r["expected"] for r in rows]
    base, inferred, enhanced = (predictions[v] for v in ("V0", "V1", "V2"))
    report = paired_report(expected, base, enhanced, spec)
    profiles = defaultdict(list)
    for i, row in enumerate(rows):
        profiles[input_key(row["inputs"])].append(i)
    profile = input_profile(rows, spec)
    label_sets = [{expected[i] for i in group} for group in profiles.values()]
    profile["conflictingGroups"] = sum(len(labels) > 1 for labels in label_sets)
    profile["distinctByAction"] = {a: sum(a in labels for labels in label_sets) for a in spec["actions"]}
    report["inputProfile"] = profile
    stages = {"V0": report["baseline"], "V1": paired_report(expected, base, inferred, spec)["enhanced"],
              "V2": report["enhanced"]}
    for version, metrics in stages.items():
        guesses = predictions[version]
        scores = [sum(guesses[i] == expected[i] for i in group) / len(group) for group in profiles.values()]
        metrics.update(
            distinctAgreement=sum(scores) / len(scores) if scores else None,
            abstentions=guesses.count("insufficient_information"),
            inconsistentGroups=sum(len({guesses[i] for i in g}) > 1 for g in profiles.values()),
        )
    report["versions"] = stages
    report["contributions"] = {}
    for name, left, right in (("records", "V0", "V1"), ("interview", "V1", "V2")):
        changed = documents[left] != documents[right]
        delta = paired_report(expected, predictions[left], predictions[right] if changed else predictions[left], spec)
        report["contributions"][name] = {
            "changed": changed,
            **{k: delta[k] for k in ("improved", "regressed", "newFalseApprovals",
                                      "abstentionToFalseApproval", "deltaPercentagePoints")},
        }
    return report


def rule_metrics(units, rows, guesses, traces):
    """V2 application is self-reported by the runner, never causal attribution."""
    metrics = {}
    for unit in units:
        if unit["status"] != "approved":
            continue
        indices = [i for i, ids in enumerate(traces) if ids and unit["id"] in ids]
        matched = sum(guesses[i] == rows[i]["expected"] for i in indices)
        metrics[unit["id"]] = {
            "reportedUses": len(indices), "matched": matched,
            "distinct": len({input_key(rows[i]["inputs"]) for i in indices}),
            "unreported": traces.count(None),
            "validation": ("mismatch" if matched < len(indices) else
                           "matched_reported_uses" if indices else "unmeasured"),
        }
    return metrics


def preview(state: dict) -> dict:
    name = state.get("confirmedSkillName") or state["skillName"]
    description = state.get("confirmedDescription") or state["workTitle"]
    return {
        "status": "review_only", "markdown": render_skill(name, description, state, require_ready=False),
        "coverage": check_coverage(state), "evaluation": state.get("comparison"),
        "plan": state["evaluationPlan"], "ruleEvidence": rule_evidence(state),
        "unconfirmedUnits": [u["id"] for u in state.get("units", []) if u["status"] != "approved"],
    }


def _blockers(state: dict, report: dict, spec: dict) -> list[str]:
    reasons = []
    if not report["total"]:
        reasons.append("no_evaluation_cases")
    if report["sourceKind"] != "provided":
        reasons.append("no_historical_evidence")
    if report["execution"] != "isolated":
        reasons.append("same_host")
    if report["reuse"]:
        reasons.append("regression_only")
    if not spec.get("minPerAction") or not spec.get("policyVersion"):
        reasons.append("criteria_not_configured")
    if report["inputProfile"]["uncoveredSlices"]:
        reasons.append("missing_required_slices")
    if report["versions"]["V2"]["inconsistentGroups"]:
        reasons.append("inconsistent_predictions")
    if report["identicalDocuments"] and report["endpointDisagreements"]:
        reasons.append("unstable_identical_documents")
    if report["inputProfile"]["conflictingGroups"]:
        reasons.append("conflicting_labels")
    if any(n < spec.get("minPerAction", 1) for n in report["inputProfile"]["distinctByAction"].values()):
        reasons.append("insufficient_action_coverage")
    if any(v["failures"] for v in report["versions"].values()):
        reasons.append("execution_failure")
    if state.get("conflicts") or check_coverage(state)["heldCandidates"]:
        reasons.append("unresolved_decisions")
    if unbound_rule_ids(state):
        reasons.append("unbound_rule")
    if report["regressed"] or (report["enhanced"]["falseApprovals"] or {}).get("count"):
        reasons.append("regression_or_false_approval")
    if not state["replay"]["passed"]:
        reasons.append("replay_not_passed")
    return reasons


def compare_versions(state: dict, model: ModelClient) -> dict:
    summary = state["evaluationPlan"]
    plan = get_plan(summary["planId"])
    if plan["draft"] != state["draftMarkdown"] or summary != plan["summary"]:
        raise ValueError("고정된 초안 또는 평가 계획이 달라졌습니다.")
    if state.get("currentTurnId") or not check_coverage(state)["passed"]:
        raise ValueError("커버리지와 규칙 승인을 먼저 확인하세요.")
    documents = version_documents(state)
    base, enhanced = documents["V0"], documents["V2"]
    spec, rows = summary["decisionSpec"], plan["cases"]
    runner = getattr(model, "model_id", model.name)
    cached = state.get("comparison") or {}
    if (cached.get("versions") and cached.get("runner") == runner
            and state.get("verifiedSkillDocument") == enhanced):
        return state
    traces = []
    predictions = version_predictions(model, documents, spec, rows, traces)
    expected = [r["expected"] for r in rows]
    report = version_report(rows, predictions, spec, documents)
    report["ruleMetrics"] = rule_metrics(state["units"], rows, predictions["V2"], traces)
    report.update({
        "sourceKind": summary["sourceKind"], "excluded": summary["excluded"],
        "execution": "same_host" if model.name == "host" else "isolated",
        "runner": runner, "reuse": bool(plan.get("runs")),
        "identicalDocuments": base == enhanced,
        "endpointDisagreements": sum(a != b for a, b in zip(predictions["V0"], predictions["V2"])),
        "interviewQuestions": len(state["turns"]),
    })
    invalidate_replay(state, reset_usable=True)
    state["verifiedSkillDocument"] = enhanced
    # All eligible cases count. Never pick the required subset after seeing errors.
    state["replay"] = {
        "total": len(expected), "matched": report["enhanced"]["matched"],
        "passed": len(set(expected)) >= 2 and expected == predictions["V2"],
    }
    report["blockers"] = _blockers(state, report, spec)
    report["status"] = ("unmeasured" if not rows else
                        "review_only" if report["blockers"] else "awaiting_author")
    if rows:
        plan.setdefault("runs", []).append({
            "documents": documents, "predictions": predictions,
            "runner": runner, "report": report,
        })
        save_state(summary["planId"], plan, collection="plans")
    state["comparison"] = report
    state["nextAction"] = "preview_business_skill" if report["blockers"] else "confirm_skill_usable"
    evaluate_sufficiency(state)
    return state
