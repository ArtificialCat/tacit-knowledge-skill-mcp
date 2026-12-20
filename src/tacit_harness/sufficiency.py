from __future__ import annotations

import json
from typing import Any

from .discovery import rule_evidence
from .domain import DomainPack
from .llm import ModelClient

REPLAY_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string"},
        "rationale": {"type": "string"},
    },
    "required": ["decision", "rationale"],
    "additionalProperties": False,
}

SYSTEM = """너는 최종 스킬과 같은 초안과 승인된 규칙만 사용해 사례의 결정을 내린다.
규칙에 없는 판단을 보태지 마라. JSON만 반환하라.
입력에는 판정 전 정보만 있다. 주어진 입력만 보고 결정하라."""


def decision_points(state: dict[str, Any]) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for signal in state.get("signals") or []:
        if signal.get("type") == "outcome_diversity":
            for outcome, evidence_ids in (signal.get("outcomes") or {}).items():
                points.append(
                    {
                        "id": f"outcome:{outcome}",
                        "evidenceIds": list(evidence_ids),
                    }
                )
        elif signal.get("type") == "repeated_entity":
            for entity in signal.get("entities") or []:
                points.append(
                    {
                        "id": f"entity:{entity['entity']}",
                        "evidenceIds": list(entity.get("evidence_ids") or []),
                    }
                )
        elif signal.get("type") == "reason_memo_gap":
            points.append(
                {
                    "id": "reason_memo_gap",
                    "evidenceIds": list(signal.get("evidence_ids") or []),
                }
            )
    if points:
        return points

    pack = state.get("pack") or {}
    outcome_field = pack.get("outcome_field", "outcome")
    id_field = pack.get("id_field", "id")
    grouped: dict[str, list[str]] = {}
    for item in state.get("evidence") or state.get("quotes") or []:
        grouped.setdefault(str(item.get(outcome_field)), []).append(str(item.get(id_field)))
    return [{"id": f"outcome:{outcome}", "evidenceIds": ids} for outcome, ids in grouped.items()]


def check_coverage(state: dict[str, Any]) -> dict[str, Any]:
    draft_review = state.get("draftReview") or {}
    if draft_review.get("sufficientWithoutTacit") and not (state.get("candidates") or []):
        return {
            "passed": True,
            "missingDecisionPoints": [],
            "unresolvedCandidates": [],
            "heldCandidates": [],
            "pendingAuthorUnits": [],
        }

    examined = {
        candidate["id"]
        for candidate in state.get("candidates") or []
        if candidate.get("status") in {"confirmed", "conflict", "held"}
    }
    covered_evidence: set[str] = set(draft_review.get("coveredEvidenceIds") or [])
    for candidate in state.get("candidates") or []:
        if candidate["id"] in examined:
            covered_evidence.update(candidate.get("evidenceIds") or [])

    missing = []
    for point in decision_points(state):
        if not set(point["evidenceIds"]) & covered_evidence:
            missing.append(point["id"])

    unresolved = [
        candidate["id"]
        for candidate in state.get("candidates") or []
        if candidate.get("status") in {"open", "interviewing", "drafted"}
    ]
    held = [
        candidate["id"]
        for candidate in state.get("candidates") or []
        if candidate.get("status") == "held"
    ]
    pending_units = [
        unit["id"]
        for unit in state.get("units") or []
        if unit.get("status") in {"ready_for_approval", "needs_revision"}
    ]
    sop_covered = set(draft_review.get("coveredEvidenceIds") or [])
    passed = not missing and not unresolved and not pending_units and (bool(examined) or bool(sop_covered))
    return {
        "passed": passed,
        "missingDecisionPoints": missing,
        "unresolvedCandidates": unresolved,
        "heldCandidates": held,
        "pendingAuthorUnits": pending_units,
    }


def extraction_ids(pack: DomainPack, state: dict[str, Any]) -> set[str]:
    ids = {str(item[pack.id_field]) for item in pack.evidence}
    for item in state.get("quotes") or state.get("evidence") or []:
        if pack.id_field in item:
            ids.add(str(item[pack.id_field]))
    return ids


def holdout_by_id(pack: DomainPack, state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(item[pack.id_field]): item for item in state.get("holdoutEvidence") or []}


def invalidate_replay(state: dict[str, Any], *, reset_usable: bool = False) -> dict[str, Any]:
    state.pop("comparison", None)
    state.pop("skillDraft", None)
    state.pop("replay", None)
    state.pop("sufficiency", None)
    state.pop("verifiedSkillDocument", None)
    if reset_usable:
        state["authorUsable"] = None
    for case in state.get("replayCases") or []:
        case["actualDecision"] = None
        case["matched"] = None
        case.pop("rationale", None)
    return state


def confirm_skill_identity(state: dict[str, Any], skill_name: str, description: str) -> dict[str, Any]:
    from .skill_draft import SKILL_NAME

    name = str(skill_name or "").strip()
    text = str(description or "").strip()
    if not SKILL_NAME.match(name) or len(name) < 2:
        raise ValueError("스킬 이름은 소문자, 숫자, 하이픈만 사용할 수 있습니다.")
    if not text:
        raise ValueError("스킬 설명이 필요합니다.")
    changed = state.get("confirmedSkillName") != name or state.get("confirmedDescription") != text
    state["confirmedSkillName"] = name
    state["confirmedDescription"] = text
    if changed and (state.get("replay") or state.get("verifiedSkillDocument")):
        return invalidate_replay(state, reset_usable=True)
    return state


def set_holdout_cases(pack: DomainPack, state: dict[str, Any], holdout: list[dict[str, Any]]) -> dict[str, Any]:
    if not holdout:
        raise ValueError("추출에 쓰지 않은 재적용 사례가 필요합니다.")
    used = extraction_ids(pack, state)
    cleaned = []
    for item in holdout:
        if pack.id_field not in item:
            raise ValueError(f"재적용 사례에 {pack.id_field} 필드가 필요합니다.")
        evidence_id = str(item[pack.id_field])
        if evidence_id in used:
            raise ValueError(f"기록 {evidence_id}는 추출에 사용되어 재적용에 쓸 수 없습니다.")
        if pack.entity_field not in item or item.get(pack.entity_field) in (None, ""):
            raise ValueError(f"재적용 사례에 {pack.entity_field} 필드가 필요합니다.")
        if item.get("inputs") in (None, ""):
            raise ValueError("재적용 사례에 판정 전 inputs가 필요합니다. memo를 입력으로 쓰지 말고 inputs를 넣거나 기록을 다시 등록하세요.")
        inputs = item["inputs"]
        cleaned.append(
            {
                pack.id_field: evidence_id,
                pack.entity_field: item[pack.entity_field],
                "inputs": inputs,
                pack.outcome_field: item.get(pack.outcome_field),
            }
        )
    state["holdoutEvidence"] = cleaned
    holdout_ids = {str(item[pack.id_field]) for item in cleaned}
    state["replayCases"] = [
        case for case in state.get("replayCases") or [] if case.get("evidenceId") in holdout_ids
    ]
    return invalidate_replay(state, reset_usable=True)


def replay_inputs(pack: DomainPack, item: dict[str, Any]) -> dict[str, Any]:
    return {
        pack.id_field: item[pack.id_field],
        pack.entity_field: item.get(pack.entity_field),
        "inputs": item.get("inputs"),
    }


def scoring_key(pack: DomainPack, item: dict[str, Any], case: dict[str, Any] | None = None) -> str:
    outcome = item.get(pack.outcome_field)
    if outcome not in (None, ""):
        return str(outcome).strip()
    expected = (case or {}).get("expectedDecision")
    if expected:
        return str(expected).strip()
    raise ValueError(f"기록 {item.get(pack.id_field)}에 채점할 outcome이 없습니다.")


def _id_field(state: dict[str, Any]) -> str:
    return str((state.get("pack") or {}).get("id_field") or "id")


def record_replay_case(state: dict[str, Any], evidence_id: str, expected_decision: str) -> dict[str, Any]:
    holdout = state.get("holdoutEvidence") or []
    if not holdout:
        raise ValueError("재적용 전에 추출에 쓰지 않은 사례를 넣어야 합니다.")
    id_field = _id_field(state)
    holdout_ids = {str(item.get(id_field) or item.get("id")) for item in holdout}
    if evidence_id not in holdout_ids:
        raise ValueError(f"기록 {evidence_id}는 추출에 쓰지 않은 재적용 사례가 아닙니다.")
    previous = next((case for case in state.get("replayCases") or [] if case["evidenceId"] == evidence_id), None)
    expected = expected_decision.strip()
    cases = [case for case in state.get("replayCases") or [] if case["evidenceId"] != evidence_id]
    cases.append(
        {
            "evidenceId": evidence_id,
            "expectedDecision": expected,
            "actualDecision": None,
            "matched": None,
        }
    )
    state["replayCases"] = cases
    changed = previous is None or str(previous.get("expectedDecision") or "") != expected
    return invalidate_replay(state, reset_usable=changed)


def run_replay(pack: DomainPack, model: ModelClient, state: dict[str, Any]) -> dict[str, Any]:
    approved = [unit for unit in state.get("units") or [] if unit.get("status") == "approved"]
    pending_inferred = [
        unit["id"]
        for unit in state.get("units") or []
        if unit.get("inferred") and unit.get("status") != "approved"
    ]
    if pending_inferred:
        raise ValueError("재적용 전에 추론된 규칙을 승인해야 합니다.")
    from .skill_draft import render_skill, resolve_skill_identity

    skill_name, description = resolve_skill_identity(state, require_confirmed=True)
    skill_document = render_skill(
        skill_name,
        description,
        state,
        require_ready=False,
    )
    if not approved and not (state.get("draftMarkdown") or "").strip():
        raise ValueError("재적용 전에 승인된 지식 단위나 스킬 초안이 필요합니다.")
    holdout = holdout_by_id(pack, state)
    if not holdout:
        raise ValueError("재적용 전에 추출에 쓰지 않은 사례를 넣어야 합니다.")
    for evidence_id, evidence in holdout.items():
        if evidence.get("inputs") in (None, ""):
            raise ValueError(
                f"기록 {evidence_id}에 판정 전 inputs가 없습니다. inputs를 넣거나 기록을 다시 등록하세요."
            )
    recorded = {case["evidenceId"]: case for case in state.get("replayCases") or []}
    cases = []
    for evidence_id, evidence in holdout.items():
        case = recorded.get(evidence_id) or {"evidenceId": evidence_id}
        cases.append(
            {
                "evidenceId": evidence_id,
                "expectedDecision": scoring_key(pack, evidence, case),
                "actualDecision": None,
                "matched": None,
            }
        )
    if not cases:
        raise ValueError("재적용 전에 추출에 쓰지 않은 사례를 넣어야 합니다.")

    used = extraction_ids(pack, state)
    results = []
    for case in cases:
        evidence_id = case["evidenceId"]
        if evidence_id in used:
            raise ValueError(f"기록 {evidence_id}는 추출에 사용되어 재적용에 쓸 수 없습니다.")
        evidence = holdout.get(evidence_id)
        if evidence is None:
            raise ValueError(f"기록 {evidence_id}를 찾을 수 없습니다.")
        judged = model.complete_json(
            SYSTEM,
            json.dumps(
                {
                    "task": "replay_case",
                    "skill_document": skill_document,
                    "evidence": replay_inputs(pack, evidence),
                },
                ensure_ascii=False,
            ),
            REPLAY_SCHEMA,
        )
        actual = judged["decision"].strip()
        results.append(
            {
                **case,
                "actualDecision": actual,
                "rationale": judged["rationale"],
                "matched": actual == case["expectedDecision"],
            }
        )
    state["replayCases"] = results
    state["replay"] = {
        "passed": all(case["matched"] for case in results),
        "matched": sum(1 for case in results if case["matched"]),
        "total": len(results),
    }
    state["verifiedSkillDocument"] = skill_document
    state.pop("sufficiency", None)
    return state


def confirm_usable(state: dict[str, Any], usable: bool) -> dict[str, Any]:
    state["authorUsable"] = bool(usable)
    return state


def evaluate_sufficiency(state: dict[str, Any]) -> dict[str, Any]:
    coverage = check_coverage(state)
    replay = state.get("replay") or {"passed": False, "matched": 0, "total": 0}
    author = state.get("authorUsable") is True
    passed = bool(coverage["passed"] and replay.get("passed") and author)
    if state.get("evaluationPlan"):
        comparison = state.get("comparison") or {}
        passed = passed and comparison.get("blockers") == [] and bool(state.get("verifiedSkillDocument"))
    result = {
        "passed": passed,
        "coverage": coverage,
        "replay": replay,
        "authorUsable": state.get("authorUsable"),
    }
    state["sufficiency"] = result
    return result


def require_sufficiency(state: dict[str, Any]) -> None:
    sufficiency = evaluate_sufficiency(state)
    if not sufficiency.get("passed"):
        raise ValueError("암묵지가 충분하다는 세 기준을 통과하기 전에는 스킬을 만들 수 없습니다.")


def _entity_field(state: dict[str, Any]) -> str:
    return str((state.get("pack") or {}).get("entity_field") or "entity")


def _public_holdout_item(item: dict[str, Any], view: dict[str, Any]) -> dict[str, Any]:
    id_field = _id_field(view)
    entity_field = _entity_field(view)
    return {
        "id": item.get(id_field) or item.get("id"),
        "entity": item.get(entity_field) or item.get("entity"),
        "inputs": item.get("inputs"),
    }


def _redact_scoring_fields(view: dict[str, Any]) -> None:
    if "holdoutEvidence" in view:
        view["holdoutEvidence"] = [
            _public_holdout_item(item, view) for item in view.get("holdoutEvidence") or []
        ]
    for case in view.get("replayCases") or []:
        case.pop("expectedDecision", None)
    resume_action = view.get("resumeAction")
    if isinstance(resume_action, dict) and "holdout" in resume_action:
        resume_action["holdout"] = [
            _public_holdout_item(item, view) for item in resume_action.get("holdout") or []
        ]
    pack = view.get("pack")
    if isinstance(pack, dict):
        pack.pop("hidden_rules", None)
        pack.pop("scripted_answers", None)


def public_session_view(state: dict[str, Any]) -> dict[str, Any]:
    view = json.loads(json.dumps(state, ensure_ascii=False))
    _redact_scoring_fields(view)
    if view.get("evaluationPlan"):
        view["ruleEvidence"] = rule_evidence(view)
        for key in ("resumeState", "resumeAction", "judgmentInbox"):
            view.pop(key, None)
    resume = view.get("resumeState")
    if isinstance(resume, dict):
        _redact_scoring_fields(resume)
    return view
