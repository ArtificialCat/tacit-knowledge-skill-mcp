import json

import pytest

from tacit_harness.agent import handle
from tacit_harness.store import load_state


EVIDENCE = [
    {"id": "R1", "outcome": "kept", "entity": "alpha", "memo": "조건이 맞으면 유지"},
    {"id": "R2", "outcome": "dropped", "entity": "beta", "memo": "조건이 없으면 제외"},
]


def host_result(task: str) -> dict:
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
        return {
            "question": "어떤 관찰 가능한 조건에서 유지하고 제외합니까?",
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
    if task == "replay_case":
        return {"decision": "dropped", "rationale": "조건이 없다"}
    raise AssertionError(task)


def start_host_session() -> dict:
    return handle(
        {
            "action": "start",
            "judge": "host",
            "mode": "live",
            "skill_name": "host-skill",
            "work_title": "기록 정리",
            "evidence": EVIDENCE,
            "session_id": "host-1",
        }
    )


def submit_pending(state: dict) -> dict:
    pending = state["pendingJudgment"]
    return handle(
        {
            "action": "submit_judgment",
            "session_id": state["sessionId"],
            "judge": "host",
            "result_json": json.dumps(host_result(pending["task"]), ensure_ascii=False),
        }
    )


def test_host_start_pauses_for_judgment_without_bedrock():
    state = start_host_session()
    assert state["judge"] == "host"
    assert state["model"] == "host"
    assert state["modelAssisted"] is True
    assert state["pendingJudgment"]["task"] == "propose_candidates"
    assert state["nextAction"] == "submit_judgment"
    assert "candidates" not in state or not state.get("candidates")
    saved = load_state("host-1")
    assert saved["pendingJudgment"]["task"] == "propose_candidates"


def test_host_judgments_open_an_author_question():
    state = start_host_session()
    state = submit_pending(state)
    assert state["pendingJudgment"]["task"] == "ask_question"
    state = submit_pending(state)
    assert "pendingJudgment" not in state
    assert state["currentTurnId"]
    question = next(turn["question"] for turn in state["turns"] if turn["id"] == state["currentTurnId"])
    assert "관찰 가능한 조건" in question


def test_host_answer_compiles_a_unit_after_judgments():
    state = start_host_session()
    state = submit_pending(state)
    state = submit_pending(state)
    state = handle(
        {
            "action": "answer",
            "session_id": "host-1",
            "judge": "host",
            "answer": "조건이 기록에 있으면 유지하고 없으면 제외합니다.",
        }
    )
    assert state["pendingJudgment"]["task"] == "compile_unit"
    state = submit_pending(state)
    assert state["pendingJudgment"]["task"] == "check_unit"
    state = submit_pending(state)
    assert state["units"][0]["status"] == "ready_for_approval"
    assert state["units"][0]["claim"].startswith("조건이 기록에 있으면")
    assert state["units"][0]["sources"] == ["작성자: 조건이 기록에 있으면 유지하고 없으면 제외합니다."]


def test_submit_judgment_rejects_missing_schema_fields():
    start_host_session()
    with pytest.raises(ValueError, match="candidates"):
        handle(
            {
                "action": "submit_judgment",
                "session_id": "host-1",
                "judge": "host",
                "result_json": "{}",
            }
        )


def test_status_can_read_a_pending_host_judgment():
    start_host_session()
    state = handle({"action": "status", "session_id": "host-1"})
    assert state["pendingJudgment"]["task"] == "propose_candidates"


def test_answer_waits_until_pending_judgment_is_submitted():
    start_host_session()
    with pytest.raises(ValueError, match="submit_judgment"):
        handle(
            {
                "action": "answer",
                "session_id": "host-1",
                "judge": "host",
                "answer": "아직 질문이 없습니다.",
            }
        )
