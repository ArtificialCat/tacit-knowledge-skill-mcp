from __future__ import annotations

import copy
import json
import os
import uuid
from typing import Any

from .cases import get_plan, prepare_evaluation
from .domain import DomainPack, list_packs, load_pack, pack_from_dict, pack_from_work, pack_to_dict
from .evaluation import compare_versions, preview
from .llm import (
    BedrockModel,
    HostModel,
    ModelClient,
    NeedsJudgment,
    judgment_task,
    validate_judgment,
)
from .loop import (
    apply_answer,
    approve_ready,
    resume_extraction,
    revise_unit,
    run_simulation,
    scripted_answer,
    start_session,
)
from .skill_draft import draft_skill
from .store import load_state, save_state
from .sufficiency import (
    check_coverage,
    confirm_skill_identity,
    confirm_usable,
    evaluate_sufficiency,
    record_replay_case,
    run_replay,
    set_holdout_cases,
)

HOST_ACTIONS = {"start", "answer", "run_replay", "submit_judgment", "revise", "resume_extraction", "compare"}


def handle(payload: dict[str, Any], model: ModelClient | None = None) -> dict[str, Any]:
    action = payload.get("action", "status")

    if action == "list_domains":
        return {"domains": list_packs()}
    if action == "prepare_evaluation":
        return prepare_evaluation(payload["draft_markdown"], payload.get("domain", ""),
                                  payload.get("records"), payload.get("decision_spec"),
                                  payload.get("source_ref", ""))
    if action == "observe_shadow":
        from .shadow import observe_shadow
        return observe_shadow(payload["session_id"], model)
    if action == "start" and payload.get("plan_id"):
        plan = get_plan(payload["plan_id"])
        if any(payload.get(k) for k in ("holdout", "domain", "evidence")):
            raise ValueError("평가 계획과 별도의 기록을 함께 넣을 수 없습니다.")
        if payload.get("draft_markdown") and payload["draft_markdown"] != plan["draft"]:
            raise ValueError("평가 계획의 초안과 다릅니다.")
        payload = {**payload, "draft_markdown": plan["draft"],
                   "_plan": {"summary": plan["summary"], "pack": plan["pack"]}}
    elif "_plan" in payload:
        raise ValueError("plan_id를 사용하세요.")

    if _uses_host(payload, model, None if action == "start" else _load_optional(payload)):
        return _handle_host(payload)

    model = model or BedrockModel()

    if action == "simulate":
        state = run_simulation(payload.get("domain", "renewal_quotes"), model)
        session_id = payload.get("session_id") or str(uuid.uuid4())
        state["sessionId"] = session_id
        save_state(session_id, state)
        return state

    if action == "start":
        pack = _pack_from_payload(payload)
        state = start_session(
            pack,
            model,
            payload.get("mode", "live"),
            payload.get("draft_markdown") or "",
            (payload.get("_plan") or {}).get("summary"),
        )
        session_id = payload.get("session_id") or str(uuid.uuid4())
        state["sessionId"] = session_id
        state["pack"] = pack_to_dict(pack)
        state["workTitle"] = pack.title
        if payload.get("skill_name") or payload.get("plan_id"):
            state["skillName"] = payload.get("skill_name") or pack.id
        if payload.get("holdout"):
            set_holdout_cases(pack, state, list(payload["holdout"]))
        save_state(session_id, state)
        return state

    session_id, state, pack = _load_session(payload)
    state = _apply_action(payload, state, pack, model)
    if action != "preview":
        save_state(session_id, state)
    return state


def _uses_host(
    payload: dict[str, Any],
    model: ModelClient | None,
    state: dict[str, Any] | None,
) -> bool:
    if model is not None:
        return False
    if payload.get("judge") == "host":
        return True
    if state and state.get("judge") == "host":
        return True
    return os.getenv("HARNESS_JUDGE") == "host"


def _load_optional(payload: dict[str, Any]) -> dict[str, Any] | None:
    session_id = payload.get("session_id")
    if not session_id:
        return None
    return load_state(session_id)


def _pack_from_payload(payload: dict[str, Any]) -> DomainPack:
    if payload.get("_plan"):
        pack = pack_from_dict(payload["_plan"]["pack"])
        pack.explicit_rules.extend(payload.get("explicit_rules") or [])
        pack.title = payload.get("work_title") or pack.title
        pack.experts = [{"name": payload.get("expert_name") or "작성자", "role": "primary"}]
        return pack
    if payload.get("evidence"):
        return pack_from_work(
            skill_name=payload.get("skill_name") or payload.get("domain") or "work-skill",
            work_title=payload.get("work_title") or "업무 판단",
            evidence=payload["evidence"],
            explicit_rules=payload.get("explicit_rules") or [],
            expert_name=payload.get("expert_name") or "작성자",
        )
    pack = load_pack(payload.get("domain", "renewal_quotes"))
    pack.explicit_rules.extend(payload.get("explicit_rules") or [])
    return pack


def _load_session(payload: dict[str, Any]) -> tuple[str, dict[str, Any], DomainPack]:
    session_id = payload.get("session_id")
    if not session_id:
        raise ValueError("session_id가 필요합니다.")
    state = load_state(session_id)
    if state is None:
        raise ValueError("세션을 찾을 수 없습니다.")
    pack = pack_from_dict(state["pack"]) if state.get("pack") else load_pack(state["domain"])
    return session_id, state, pack


def _apply_action(
    payload: dict[str, Any],
    state: dict[str, Any],
    pack: DomainPack,
    model: ModelClient,
) -> dict[str, Any]:
    action = payload.get("action", "status")
    plan = state.get("evaluationPlan")
    if plan and action in {"set_holdout", "record_replay_case", "run_replay"}:
        raise ValueError("고정된 평가 계획에는 compare_skill_versions를 사용하세요.")
    if action in {"compare", "preview"}:
        if not plan or (payload.get("plan_id") and plan["planId"] != payload["plan_id"]):
            raise ValueError("이 세션의 평가 계획이 필요합니다.")
        if action == "preview":
            return preview(state)
        if payload.get("runner") == "bedrock":
            model = BedrockModel()
        return compare_versions(state, model)
    if plan and action == "confirm_usable" and payload.get("usable"):
        if (state.get("comparison") or {}).get("blockers", ["not_evaluated"]):
            raise ValueError("평가 조건을 충족하기 전에는 검토용 초안만 볼 수 있습니다.")
    if plan and action == "revise" and (state.get("currentTurnId") or state.get("interviewStopped")):
        raise ValueError("질문 중이거나 중단한 세션입니다.")
    if action == "answer":
        if payload.get("turn_id") and payload["turn_id"] != state.get("currentTurnId"):
            raise ValueError("이미 처리되었거나 현재 질문과 다른 turn_id입니다.")
        answer = payload.get("answer")
        if not answer and state.get("mode") == "simulate":
            turn = next(item for item in state["turns"] if item["id"] == state["currentTurnId"])
            answer = scripted_answer(pack, turn["expert"])
        if not answer or not answer.strip():
            raise ValueError("answer가 필요합니다.")
        return apply_answer(pack, model, state, answer)
    if action == "approve":
        unit_ids = payload.get("unit_ids") or []
        if isinstance(unit_ids, str):
            unit_ids = json.loads(unit_ids)
        procedure_steps = payload.get("procedure_steps") or {}
        if isinstance(procedure_steps, str):
            procedure_steps = json.loads(procedure_steps) if procedure_steps else {}
        return approve_ready(state, list(unit_ids), dict(procedure_steps))
    if action == "revise":
        unit_id = payload.get("unit_id")
        if not unit_id:
            raise ValueError("unit_id가 필요합니다.")
        return revise_unit(pack, model, state, unit_id)
    if action == "resume_extraction":
        return resume_extraction(pack, model, state)
    if action == "check_coverage":
        state["coverage"] = check_coverage(state)
        evaluate_sufficiency(state)
        return state
    if action == "set_holdout":
        holdout = payload.get("holdout") or payload.get("evidence") or []
        set_holdout_cases(pack, state, list(holdout))
        return state
    if action == "record_replay_case":
        evidence_id = payload.get("evidence_id")
        expected = payload.get("expected_decision")
        if not evidence_id or not expected:
            raise ValueError("evidence_id와 expected_decision이 필요합니다.")
        record_replay_case(state, evidence_id, expected)
        return state
    if action == "run_replay":
        run_replay(pack, model, state)
        evaluate_sufficiency(state)
        return state
    if action == "confirm_identity":
        skill_name = payload.get("skill_name")
        description = payload.get("description")
        if not skill_name or not description:
            raise ValueError("skill_name과 description이 필요합니다.")
        confirm_skill_identity(state, skill_name, description)
        evaluate_sufficiency(state)
        return state
    if action == "confirm_usable":
        if "usable" not in payload:
            raise ValueError("usable이 필요합니다.")
        confirm_usable(state, bool(payload["usable"]))
        evaluate_sufficiency(state)
        if plan and state.get("comparison"):
            state["comparison"]["status"] = "ready" if state["sufficiency"]["passed"] else "review_only"
            state["nextAction"] = "draft_business_skill" if state["sufficiency"]["passed"] else "preview_business_skill"
            if not state["authorUsable"]:
                state.pop("skillDraft", None)
        return state
    if action == "draft_skill":
        state["skillDraft"] = draft_skill(
            payload.get("skill_name") or "",
            payload.get("description") or "",
            state,
        )
        return state
    if action != "status":
        raise ValueError(f"지원하지 않는 action입니다: {action}")
    return state


def _handle_host(payload: dict[str, Any]) -> dict[str, Any]:
    action = payload.get("action", "status")
    if action == "start":
        pack = _pack_from_payload(payload)
        session_id = payload.get("session_id") or str(uuid.uuid4())
        resume_state = {
            "sessionId": session_id,
            "domain": pack.id,
            "mode": payload.get("mode", "live"),
            "judge": "host",
            "model": "host",
            "modelAssisted": True,
            "pack": pack_to_dict(pack),
            "workTitle": pack.title,
            "skillName": payload.get("skill_name") or pack.id,
            "draftMarkdown": payload.get("draft_markdown") or "",
            "holdoutEvidence": list(payload.get("holdout") or []),
            **({"evaluationPlan": payload["_plan"]["summary"]} if payload.get("_plan") else {}),
        }
        return _run_host(
            session_id,
            pack,
            resume_state,
            {
                "action": "start",
                "mode": payload.get("mode", "live"),
                "draft_markdown": payload.get("draft_markdown") or "",
                "holdout": list(payload.get("holdout") or []),
            },
            [],
        )

    session_id, state, pack = _load_session(payload)
    if action == "submit_judgment":
        return _submit_judgment(session_id, state, pack, payload)
    if action == "status":
        return state

    if state.get("pendingJudgment"):
        raise ValueError("먼저 pendingJudgment에 대한 submit_judgment가 필요합니다.")
    if action == "preview":
        return _apply_action(payload, state, pack, HostModel())

    if action in HOST_ACTIONS:
        resume_state = copy.deepcopy(state)
        _clear_host_pause(resume_state)
        return _run_host(session_id, pack, resume_state, _resume_payload(payload), [])

    state = _apply_action(payload, state, pack, HostModel())
    save_state(session_id, state)
    return state


def _resume_payload(payload: dict[str, Any]) -> dict[str, Any]:
    action = payload.get("action")
    resume = {"action": action}
    if action == "answer":
        resume["answer"] = payload.get("answer")
        resume["turn_id"] = payload.get("turn_id")
    if action == "revise":
        resume["unit_id"] = payload.get("unit_id")
    if action == "compare":
        resume.update(plan_id=payload.get("plan_id"), runner=payload.get("runner", "host"))
    return resume


def _submit_judgment(
    session_id: str,
    state: dict[str, Any],
    pack: DomainPack,
    payload: dict[str, Any],
) -> dict[str, Any]:
    pending = state.get("pendingJudgment")
    resume_action = state.get("resumeAction")
    resume_state = state.get("resumeState")
    if not pending or not resume_action or resume_state is None:
        raise ValueError("대기 중인 호스트 판단이 없습니다.")
    raw = payload.get("result_json")
    if not raw:
        raise ValueError("result_json이 필요합니다.")
    result = validate_judgment(json.loads(raw), pending["schema"])
    inbox = list(state.get("judgmentInbox") or [])
    inbox.append(result)
    return _run_host(session_id, pack, copy.deepcopy(resume_state), resume_action, inbox)


def _run_host(
    session_id: str,
    pack: DomainPack,
    resume_state: dict[str, Any],
    resume_action: dict[str, Any],
    inbox: list[dict[str, Any]],
) -> dict[str, Any]:
    model = HostModel(inbox)
    working = copy.deepcopy(resume_state)
    try:
        if resume_action["action"] == "start":
            state = start_session(
                pack,
                model,
                resume_action.get("mode", "live"),
                resume_action.get("draft_markdown") or resume_state.get("draftMarkdown") or "",
                resume_state.get("evaluationPlan"),
            )
            state["sessionId"] = session_id
            state["pack"] = pack_to_dict(pack)
            state["workTitle"] = pack.title
            state["skillName"] = resume_state.get("skillName") or pack.id
            holdout = resume_action.get("holdout") or resume_state.get("holdoutEvidence") or []
            if holdout:
                set_holdout_cases(pack, state, list(holdout))
        else:
            state = _apply_action(resume_action, working, pack, model)
    except NeedsJudgment:
        paused = copy.deepcopy(resume_state)
        paused["sessionId"] = session_id
        paused["pack"] = pack_to_dict(pack)
        paused["judge"] = "host"
        paused["model"] = "host"
        paused["modelAssisted"] = True
        paused["judgmentInbox"] = inbox
        paused["resumeAction"] = resume_action
        paused["resumeState"] = copy.deepcopy(resume_state)
        pending = model.pending or {}
        paused["pendingJudgment"] = {
            "id": f"J-{len(inbox) + 1}",
            "task": judgment_task(pending.get("user", "")),
            "system": pending.get("system", ""),
            "user": pending.get("user", ""),
            "schema": pending.get("schema", {}),
        }
        paused["nextAction"] = "submit_judgment"
        save_state(session_id, paused)
        return paused

    state["sessionId"] = session_id
    state["pack"] = pack_to_dict(pack)
    state["judge"] = "host"
    state["model"] = "host"
    state["modelAssisted"] = True
    _clear_host_pause(state)
    save_state(session_id, state)
    return state


def _clear_host_pause(state: dict[str, Any]) -> None:
    for key in ("pendingJudgment", "judgmentInbox", "resumeAction", "resumeState"):
        state.pop(key, None)
