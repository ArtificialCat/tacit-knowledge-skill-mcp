import json

import pytest

from tacit_harness.agent import handle
from tacit_harness.domain import pack_from_work
from tacit_harness.llm import ScriptedModel
from tacit_harness.loop import apply_answer, approve_ready, start_session
from tacit_harness.sufficiency import check_coverage


EVIDENCE = [
    {"id": "R1", "outcome": "kept", "entity": "alpha", "memo": "조건이 맞으면 유지"},
    {"id": "R2", "outcome": "dropped", "entity": "beta", "memo": "조건이 없으면 제외"},
]


def pack():
    return pack_from_work("guard-skill", "기록 정리", EVIDENCE)


def responder_factory(*, faithful: bool = True, question_ids: list[str] | None = None, follow_up: str = ""):
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        task = payload["task"]
        if task == "propose_candidates":
            return {
                "candidates": [
                    {
                        "id": "K1",
                        "title": "유지와 제외의 기준",
                        "why": "결과가 갈린 기록의 기준을 확인한다.",
                        "evidence_ids": ["R1", "R2"],
                        "priority": "high",
                        "needs_cross_check": False,
                    }
                ]
            }
        if task == "ask_question":
            responder.last_ask = payload
            candidate_id = payload["candidate"]["id"]
            return {
                "question": f"{candidate_id}: 두 기록의 결과가 다른 관찰 가능한 조건은 무엇입니까?",
                "evidence_ids": question_ids if question_ids is not None else ["R1"],
            }
        if task == "compile_unit":
            return {
                "claim": "조건이 기록에 있으면 유지하고, 없으면 제외한다.",
                "applies_when": ["조건이 기록에 있을 때"],
                "does_not_apply_when": ["조건이 기록에 없을 때"],
                "signals": ["조건 유무"],
                "action": "조건 유무를 확인한 뒤 유지 여부를 정한다.",
                "novice_mistake": "결과만 보고 조건을 확인하지 않는다.",
            }
        if task == "check_unit":
            return {
                "ready": True,
                "faithful": faithful,
                "gaps": [],
                "contradictions": [] if faithful else ["작성자는 확인을 요청했는데 단위는 바로 기록하라고 한다."],
                "follow_up": follow_up or "작성자 답과 다른 부분을 다시 묻는다.",
            }
        raise AssertionError(task)

    responder.last_ask = None
    return responder


def test_question_keeps_contrasting_records_when_model_returns_one_id():
    model = ScriptedModel(responder_factory(question_ids=["R1"]))
    state = start_session(pack(), model, "live")
    turn = next(item for item in state["turns"] if item["id"] == state["currentTurnId"])
    assert set(turn["evidenceIds"]) >= {"R1", "R2"}
    assert {item["id"] for item in turn["evidence"]} >= {"R1", "R2"}
    ask_payload = json.loads(model.calls[1]["user"])
    assert ask_payload["interview_policy"]
    assert len(ask_payload["evidence"]) >= 2


def test_unfaithful_unit_is_held_instead_of_asking_again():
    model = ScriptedModel(responder_factory(faithful=False, follow_up="작성자가 확인을 요청한 조건을 다시 묻는다."))
    state = start_session(pack(), model, "live")
    state = apply_answer(pack(), model, state, "작성자한테 확인하지뭐.")
    assert state["units"][0]["status"] == "blocked"
    assert state["candidates"][0]["status"] == "held"
    assert state["currentTurnId"] is None
    assert state["units"][0]["sources"] == ["작성자: 작성자한테 확인하지뭐."]


def test_approve_requires_author_confirmed_unit_ids():
    model = ScriptedModel(responder_factory())
    state = start_session(pack(), model, "live")
    state = apply_answer(pack(), model, state, "조건이 기록에 있으면 유지하고 없으면 제외합니다.")
    assert state["units"][0]["status"] == "ready_for_approval"
    with pytest.raises(ValueError, match="지식 단위 id"):
        approve_ready(state)
    approve_ready(state, ["KU-K1"])
    assert state["units"][0]["status"] == "approved"


def test_approve_can_set_author_confirmed_procedure_step():
    model = ScriptedModel(responder_factory())
    state = start_session(pack(), model, "live")
    state = apply_answer(pack(), model, state, "조건이 기록에 있으면 유지하고 없으면 제외합니다.")
    assert state["units"][0]["status"] == "ready_for_approval"
    approve_ready(state, ["KU-K1"], {"KU-K1": "2"})
    assert state["units"][0]["status"] == "approved"
    assert state["units"][0]["procedureStep"] == "2"

    handle(
        {
            "action": "start",
            "mode": "live",
            "skill_name": "guard-skill",
            "work_title": "기록 정리",
            "evidence": EVIDENCE,
            "session_id": "approve-step-1",
        },
        ScriptedModel(responder_factory()),
    )
    answered = handle(
        {
            "action": "answer",
            "session_id": "approve-step-1",
            "answer": "조건이 기록에 있으면 유지하고 없으면 제외합니다.",
        },
        ScriptedModel(responder_factory()),
    )
    approved = handle(
        {
            "action": "approve",
            "session_id": "approve-step-1",
            "unit_ids": ["KU-K1"],
            "procedure_steps": {"KU-K1": "1"},
        },
        ScriptedModel(responder_factory()),
    )
    assert answered["units"][0]["status"] == "ready_for_approval"
    assert approved["units"][0]["procedureStep"] == "1"


def test_held_candidate_does_not_block_coverage_when_records_were_asked():
    state = {
        "signals": [
            {
                "type": "outcome_diversity",
                "outcomes": {"kept": ["R1"], "dropped": ["R2"]},
            }
        ],
        "candidates": [
            {"id": "K1", "status": "confirmed", "evidenceIds": ["R1", "R2"]},
            {"id": "K2", "status": "held", "evidenceIds": ["R2"]},
        ],
        "units": [{"id": "KU-K1", "status": "approved"}],
    }
    result = check_coverage(state)
    assert result["passed"] is True
    assert "K2" in result["heldCandidates"]


def test_ready_unit_waits_for_author_before_coverage_passes():
    state = {
        "signals": [
            {
                "type": "outcome_diversity",
                "outcomes": {"kept": ["R1"], "dropped": ["R2"]},
            }
        ],
        "candidates": [
            {"id": "K1", "status": "confirmed", "evidenceIds": ["R1", "R2"]},
        ],
        "units": [{"id": "KU-K1", "status": "ready_for_approval"}],
    }
    result = check_coverage(state)
    assert result["passed"] is False
    assert "KU-K1" in result["pendingAuthorUnits"]


def test_resume_extraction_reopens_missing_decision_point():
    handle(
        {
            "action": "start",
            "mode": "live",
            "skill_name": "resume-skill",
            "work_title": "기록 정리",
            "evidence": EVIDENCE,
            "session_id": "resume-1",
        },
        ScriptedModel(responder_factory()),
    )
    from tacit_harness.store import load_state, save_state

    state = load_state("resume-1")
    state["candidates"][0]["status"] = "confirmed"
    state["candidates"][0]["evidenceIds"] = ["R1"]
    state["units"] = [
        {
            "id": "KU-K1",
            "candidateId": "K1",
            "status": "approved",
            "claim": "유지",
            "appliesWhen": [],
            "doesNotApplyWhen": [],
            "signals": [],
            "action": "",
            "noviceMistake": "",
        }
    ]
    state["currentTurnId"] = None
    save_state("resume-1", state)

    resumed = handle(
        {"action": "resume_extraction", "session_id": "resume-1"},
        ScriptedModel(responder_factory()),
    )
    assert any(candidate["id"].startswith("M-") for candidate in resumed["candidates"])
    assert resumed["currentTurnId"]


def test_unknown_answer_holds_candidate_and_moves_on():
    model = ScriptedModel(responder_factory())
    state = start_session(pack(), model, "live")
    state = apply_answer(pack(), model, state, "모르겠다")
    assert state["candidates"][0]["status"] == "held"
    assert state["currentTurnId"] is None
    assert state["nextAction"] == "stop"


def test_stop_answer_ends_the_interview():
    model = ScriptedModel(responder_factory())
    state = start_session(pack(), model, "live")
    state = apply_answer(pack(), model, state, "그만")
    assert state["currentTurnId"] is None
    assert state["nextAction"] == "review_units"
    assert state["candidates"][0]["status"] == "held"


def test_optional_junior_gap_does_not_keep_asking():
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        task = payload["task"]
        base = responder_factory()
        if task == "check_unit":
            return {
                "ready": False,
                "faithful": True,
                "gaps": ["주니어가 흔히 하는 실수가 답에 없다"],
                "contradictions": [],
                "follow_up": "주니어 실수를 묻는다.",
            }
        return base(_system, user, _schema)

    model = ScriptedModel(responder)
    state = start_session(pack(), model, "live")
    state = apply_answer(pack(), model, state, "조건이 기록에 있으면 유지하고 없으면 제외합니다.")
    assert state["units"][0]["status"] == "ready_for_approval"
    assert state["currentTurnId"] is None


def test_resume_does_not_reopen_records_already_attached_to_a_candidate():
    handle(
        {
            "action": "start",
            "mode": "live",
            "skill_name": "resume-held",
            "work_title": "기록 정리",
            "evidence": EVIDENCE,
            "session_id": "resume-held-1",
        },
        ScriptedModel(responder_factory()),
    )
    from tacit_harness.store import load_state, save_state

    state = load_state("resume-held-1")
    state["candidates"][0]["status"] = "held"
    state["candidates"][0]["evidenceIds"] = ["R1", "R2"]
    state["currentTurnId"] = None
    save_state("resume-held-1", state)
    resumed = handle(
        {"action": "resume_extraction", "session_id": "resume-held-1"},
        ScriptedModel(responder_factory()),
    )
    assert [candidate["id"] for candidate in resumed["candidates"]] == ["K1"]
    assert resumed["candidates"][0]["status"] == "held"
    assert resumed["currentTurnId"] is None


def test_repeated_question_holds_candidate_instead_of_asking_again():
    def responder(_system: str, user: str, _schema: dict):
        payload = json.loads(user)
        task = payload["task"]
        if task == "propose_candidates":
            return {
                "candidates": [
                    {
                        "id": "K1",
                        "title": "첫 기준",
                        "why": "첫 기준을 확인한다.",
                        "evidence_ids": ["R1", "R2"],
                        "priority": "high",
                        "needs_cross_check": False,
                    },
                    {
                        "id": "K2",
                        "title": "둘째 기준",
                        "why": "둘째 기준을 확인한다.",
                        "evidence_ids": ["R1", "R2"],
                        "priority": "medium",
                        "needs_cross_check": False,
                    },
                ]
            }
        if task == "ask_question":
            return {
                "question": "두 기록의 결과가 다른 관찰 가능한 조건은 무엇입니까?",
                "evidence_ids": ["R1", "R2"],
            }
        if task == "compile_unit":
            return {
                "claim": "조건이 기록에 있으면 유지하고, 없으면 제외한다.",
                "applies_when": ["조건이 기록에 있을 때"],
                "does_not_apply_when": ["조건이 기록에 없을 때"],
                "signals": ["조건 유무"],
                "action": "조건 유무를 확인한 뒤 유지 여부를 정한다.",
                "novice_mistake": "결과만 보고 조건을 확인하지 않는다.",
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

    state = start_session(pack(), ScriptedModel(responder), "live")
    state = apply_answer(pack(), ScriptedModel(responder), state, "조건이 있으면 유지하고 없으면 제외합니다.")
    held = next(candidate for candidate in state["candidates"] if candidate["id"] == "K2")
    assert held["status"] == "held"
    assert state["currentTurnId"] is None
    assert sum(1 for turn in state["turns"] if turn.get("answer")) == 1
