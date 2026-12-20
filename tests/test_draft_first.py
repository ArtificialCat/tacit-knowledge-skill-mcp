import json

from tacit_harness.agent import handle
from tacit_harness.domain import pack_from_work
from tacit_harness.llm import ScriptedModel
from tacit_harness.loop import start_session
from tacit_harness.skill_draft import draft_skill
from tacit_harness.sufficiency import (
    check_coverage,
    confirm_skill_identity,
    confirm_usable,
    evaluate_sufficiency,
    record_replay_case,
    run_replay,
    set_holdout_cases,
)


EVIDENCE = [
    {"id": "R1", "outcome": "kept", "entity": "alpha", "memo": "조건이 맞으면 유지"},
    {"id": "R2", "outcome": "dropped", "entity": "beta", "memo": "조건이 없으면 제외"},
]

DRAFT = """---
name: keep-or-drop
description: 조건이 있으면 유지하고 없으면 제외한다.
---

# 기록 정리

## 명시 규칙

- 조건이 기록에 있으면 유지한다.
- 조건이 기록에 없으면 제외한다.
"""


def pack():
    return pack_from_work("keep-or-drop", "기록 정리", EVIDENCE)


def review_responder(*, sufficient: bool):
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        task = payload["task"]
        if task == "review_draft":
            if sufficient:
                return {
                    "sufficient_without_tacit": True,
                    "explicit_rules": ["조건이 있으면 유지하고 없으면 제외한다."],
                    "covered_evidence_ids": ["R1", "R2"],
                    "summary": "초안 규칙만으로 두 기록의 결과를 설명할 수 있다.",
                    "inferred_units": [],
                    "gaps": [],
                }
            return {
                "sufficient_without_tacit": False,
                "explicit_rules": ["조건이 있으면 유지한다."],
                "covered_evidence_ids": ["R1"],
                "summary": "제외 조건이 초안에 없다.",
                "inferred_units": [],
                "gaps": [
                    {
                        "id": "G1",
                        "title": "제외하는 관찰 조건",
                        "why": "초안이 dropped 기록의 제외 기준을 말하지 않는다.",
                        "evidence_ids": ["R1", "R2"],
                        "priority": "high",
                        "needs_cross_check": False,
                    }
                ],
            }
        if task == "ask_question":
            return {
                "question": "초안이 설명하지 못하는 제외 조건은 무엇입니까?",
                "evidence_ids": ["R1", "R2"],
            }
        if task == "replay_case":
            return {"decision": "dropped", "rationale": "초안 규칙"}
        raise AssertionError(task)

    return responder


def test_sufficient_draft_skips_interview():
    model = ScriptedModel(review_responder(sufficient=True))
    state = start_session(pack(), model, "live", DRAFT)
    assert state["draftReview"]["sufficientWithoutTacit"] is True
    assert state["candidates"] == []
    assert state["currentTurnId"] is None
    assert state["nextAction"] == "check_sufficiency"
    assert check_coverage(state)["passed"] is True
    tasks = [json.loads(call["user"])["task"] for call in model.calls]
    assert tasks == ["review_draft"]


def test_draft_gaps_become_the_only_interview_candidates():
    model = ScriptedModel(review_responder(sufficient=False))
    state = start_session(pack(), model, "live", DRAFT)
    assert state["draftReview"]["sufficientWithoutTacit"] is False
    assert [candidate["id"] for candidate in state["candidates"]] == ["G1"]
    assert state["currentTurnId"]
    question = next(turn["question"] for turn in state["turns"] if turn["id"] == state["currentTurnId"])
    assert "초안이 설명하지 못하는" in question


def test_sufficient_draft_can_pass_replay_without_extracted_units():
    state = {
        "draftMarkdown": DRAFT,
        "draftReview": {
            "sufficientWithoutTacit": True,
            "explicitRules": ["조건이 있으면 유지하고 없으면 제외한다."],
        },
        "candidates": [],
        "units": [],
        "evidence": EVIDENCE,
        "pack": {
            "id": "keep-or-drop",
            "title": "기록 정리",
            "explicit_rules": [],
            "experts": [{"name": "작성자", "role": "primary"}],
            "evidence": EVIDENCE,
            "id_field": "id",
            "outcome_field": "outcome",
            "entity_field": "entity",
            "memo_field": "memo",
            "reason_field": None,
            "hidden_rules": [],
            "scripted_answers": {},
        },
    }
    set_holdout_cases(
        pack(),
        state,
        [{"id": "H2", "outcome": "dropped", "entity": "gamma", "inputs": {"condition": "없음"}}],
    )
    confirm_skill_identity(state, "keep-or-drop", "기록 정리")
    record_replay_case(state, "H2", "dropped")
    seen = {}

    def responder(system, user, schema):
        payload = json.loads(user)
        if payload["task"] == "replay_case":
            seen["document"] = payload["skill_document"]
        return review_responder(sufficient=True)(system, user, schema)

    run_replay(pack(), ScriptedModel(responder), state)
    confirm_usable(state, True)
    result = evaluate_sufficiency(state)
    assert result["passed"] is True
    markdown = draft_skill("keep-or-drop", "기록 정리", state)
    assert seen["document"] == markdown
    assert "조건이 기록에 있으면 유지한다." in markdown
    assert "추출된 암묵지" not in markdown


def test_host_start_with_draft_pauses_for_review():
    state = handle(
        {
            "action": "start",
            "judge": "host",
            "mode": "live",
            "skill_name": "keep-or-drop",
            "work_title": "기록 정리",
            "evidence": EVIDENCE,
            "draft_markdown": DRAFT,
            "session_id": "draft-host-1",
        }
    )
    assert state["pendingJudgment"]["task"] == "review_draft"
    reviewed = handle(
        {
            "action": "submit_judgment",
            "session_id": "draft-host-1",
            "judge": "host",
            "result_json": json.dumps(
                {
                    "sufficient_without_tacit": True,
                    "explicit_rules": ["조건이 있으면 유지하고 없으면 제외한다."],
                    "covered_evidence_ids": ["R1", "R2"],
                    "summary": "초안으로 충분하다.",
                    "inferred_units": [],
                    "gaps": [],
                },
                ensure_ascii=False,
            ),
        }
    )
    assert "pendingJudgment" not in reviewed
    assert reviewed["currentTurnId"] is None
    assert reviewed["draftReview"]["sufficientWithoutTacit"] is True


def test_sop_covered_record_is_not_reasked():
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        task = payload["task"]
        if task == "review_draft":
            return {
                "sufficient_without_tacit": False,
                "explicit_rules": ["조건이 있으면 유지한다."],
                "covered_evidence_ids": ["R1"],
                "summary": "유지 기록은 초안이 설명하고, 제외 기록만 비어 있다.",
                "inferred_units": [],
                "gaps": [
                    {
                        "id": "G1",
                        "title": "제외하는 관찰 조건",
                        "why": "초안이 dropped 기록의 제외 기준을 말하지 않는다.",
                        "evidence_ids": ["R2"],
                        "priority": "high",
                        "needs_cross_check": False,
                    }
                ],
            }
        if task == "ask_question":
            return {
                "question": "초안이 설명하지 못하는 제외 조건은 무엇입니까?",
                "evidence_ids": ["R2"],
            }
        raise AssertionError(task)

    state = start_session(pack(), ScriptedModel(responder), "live", DRAFT)
    assert [candidate["id"] for candidate in state["candidates"]] == ["G1"]
    asked = next(turn for turn in state["turns"] if turn["id"] == state["currentTurnId"])
    assert asked["evidenceIds"] == ["R2"]
    assert state["candidates"][0]["evidenceIds"] == ["R2"]

    state["candidates"][0]["status"] = "confirmed"
    state["units"] = [
        {
            "id": "KU-G1",
            "candidateId": "G1",
            "status": "approved",
            "claim": "조건이 없으면 제외한다.",
            "appliesWhen": ["조건이 없다"],
            "doesNotApplyWhen": [],
            "signals": ["조건"],
            "action": "제외한다.",
            "noviceMistake": "",
        }
    ]
    coverage = check_coverage(state)
    assert coverage["passed"] is True
    assert "outcome:kept" not in coverage["missingDecisionPoints"]


def test_inferred_units_skip_interview_and_wait_for_author():
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        if payload["task"] != "review_draft":
            raise AssertionError(payload["task"])
        return {
            "sufficient_without_tacit": False,
            "explicit_rules": [],
            "covered_evidence_ids": ["R1", "R2"],
            "summary": "기록 메모에서 유지와 제외 조건을 읽을 수 있다.",
            "inferred_units": [
                {
                    "id": "I1",
                    "title": "조건 유무로 유지와 제외를 가른다",
                    "claim": "조건이 기록에 있으면 유지하고, 없으면 제외한다.",
                    "applies_when": ["기록에 조건 유무가 있을 때"],
                    "does_not_apply_when": ["조건 유무를 기록에서 확인할 수 없을 때"],
                    "signals": ["조건 유무"],
                    "action": "조건이 있으면 유지하고 없으면 제외한다.",
                    "novice_mistake": "결과만 보고 조건을 확인하지 않는다.",
                    "evidence_ids": ["R1", "R2"],
                    "procedure_step": "1",
                }
            ],
            "gaps": [],
        }

    state = start_session(pack(), ScriptedModel(responder), "live", DRAFT)
    assert state["currentTurnId"] is None
    assert state["nextAction"] == "check_sufficiency"
    assert state["units"][0]["status"] == "ready_for_approval"
    assert state["units"][0]["inferred"] is True
    assert state["units"][0]["procedureStep"] == "1"
    assert state["candidates"][0]["status"] == "confirmed"
    coverage = check_coverage(state)
    assert coverage["passed"] is False
    assert "KU-I1" in coverage["pendingAuthorUnits"]


PROCEDURE_DRAFT = """---
name: keep-or-drop
description: 조건이 있으면 유지하고 없으면 제외한다.
---

# 기록 정리

## 절차

1. 조건 유무를 확인한다.
2. 유지 또는 제외를 결정한다.
"""


def test_compile_unit_receives_draft_procedure_steps():
    seen = {}

    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        task = payload["task"]
        if task == "review_draft":
            seen["review"] = payload
            return {
                "sufficient_without_tacit": False,
                "explicit_rules": [],
                "covered_evidence_ids": ["R1"],
                "summary": "제외 조건이 초안에 없다.",
                "inferred_units": [],
                "gaps": [
                    {
                        "id": "G1",
                        "title": "제외하는 관찰 조건",
                        "why": "초안이 dropped 기록의 제외 기준을 말하지 않는다.",
                        "evidence_ids": ["R1", "R2"],
                        "priority": "high",
                        "needs_cross_check": False,
                    }
                ],
            }
        if task == "ask_question":
            return {
                "question": "초안이 설명하지 못하는 제외 조건은 무엇입니까?",
                "evidence_ids": ["R1", "R2"],
            }
        if task == "compile_unit":
            seen["compile"] = payload
            return {
                "claim": "조건이 없으면 제외한다.",
                "applies_when": ["조건이 없다"],
                "does_not_apply_when": ["조건이 있다"],
                "signals": ["조건"],
                "action": "제외한다.",
                "novice_mistake": "조건을 보지 않는다.",
                "procedure_step": "2",
            }
        if task == "check_unit":
            return {
                "ready": True,
                "faithful": True,
                "gaps": [],
                "contradictions": [],
                "follow_up": "",
            }
        raise AssertionError(task)

    model = ScriptedModel(responder)
    state = start_session(pack(), model, "live", PROCEDURE_DRAFT)
    assert seen["review"]["procedure_steps"] == [
        {"id": "1", "text": "조건 유무를 확인한다."},
        {"id": "2", "text": "유지 또는 제외를 결정한다."},
    ]
    state = apply_answer_from_draft(state, model)
    assert seen["compile"]["procedure_steps"][1]["id"] == "2"
    assert "유지 또는 제외를 결정한다." in seen["compile"]["draft"]
    assert state["units"][0]["procedureStep"] == "2"


def apply_answer_from_draft(state, model):
    from tacit_harness.loop import apply_answer

    return apply_answer(pack(), model, state, "조건이 없으면 제외합니다.")


def test_inferred_unit_without_procedure_step_still_starts():
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        if payload["task"] != "review_draft":
            raise AssertionError(payload["task"])
        return {
            "sufficient_without_tacit": False,
            "explicit_rules": [],
            "covered_evidence_ids": ["R1", "R2"],
            "summary": "기록에서 규칙을 읽을 수 있다.",
            "inferred_units": [
                {
                    "id": "I1",
                    "title": "조건 유무로 유지와 제외를 가른다",
                    "claim": "조건이 기록에 있으면 유지하고, 없으면 제외한다.",
                    "applies_when": ["기록에 조건 유무가 있을 때"],
                    "does_not_apply_when": ["조건 유무를 기록에서 확인할 수 없을 때"],
                    "signals": ["조건 유무"],
                    "action": "조건이 있으면 유지하고 없으면 제외한다.",
                    "novice_mistake": "결과만 보고 조건을 확인하지 않는다.",
                    "evidence_ids": ["R1", "R2"],
                }
            ],
            "gaps": [],
        }

    state = start_session(pack(), ScriptedModel(responder), "live", DRAFT)
    assert state["units"][0]["procedureStep"] == ""
    assert state["units"][0]["status"] == "ready_for_approval"
