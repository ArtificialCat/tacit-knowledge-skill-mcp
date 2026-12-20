import json

import pytest

from tacit_harness import mcp_server as mcp
from tacit_harness import store


DRAFT = "## 절차\n\n1. 법무 검토 상태를 확인하고 할인 여부를 결정한다."
EVIDENCE = [
    {"id": "R1", "outcome": "승인", "entity": "A", "memo": "검토 미완료, 만료 임박"},
    {"id": "R2", "outcome": "보류", "entity": "B", "memo": "검토 미완료"},
]
QUESTION = {
    "question": "만료가 임박해도 법무 검토가 끝날 때까지 기다리나요?",
    "decision_options": ["바로 승인", "검토까지 보류"],
    "reason": "만료 임박 시 예외가 가능한지 기록만으로 알 수 없다.",
    "evidence_ids": ["R1", "R2"],
}
SKIP = {"question": "", "decision_options": [], "reason": "앞선 답변으로 결정됨", "evidence_ids": []}


@pytest.fixture(autouse=True)
def local_state(monkeypatch, tmp_path):
    monkeypatch.delenv("HARNESS_STATE_BUCKET", raising=False)
    monkeypatch.setattr(store, "LOCAL_DIR", tmp_path)


def submit(state, result):
    return json.loads(mcp.submit_judgment(state["sessionId"], json.dumps(result)))


def start(*titles, ids=("R1", "R2"), covered=()):
    session = json.loads(mcp.start_skill_extraction(
        "renewal", "갱신 할인", evidence_json=json.dumps(EVIDENCE), draft_markdown=DRAFT,
        explicit_rules_json=json.dumps(["계약 기간을 확인한다."]),
    ))
    return submit(session, {
        "sufficient_without_tacit": False,
        "explicit_rules": ["법무 검토 상태 확인"],
        "covered_evidence_ids": list(covered),
        "summary": "검토 중 예외가 불명확하다.",
        "inferred_units": [],
        "gaps": [
            {"id": f"G{i}", "title": title, "why": title, "evidence_ids": list(ids),
             "priority": "high", "needs_cross_check": False}
            for i, title in enumerate(titles, 1)
        ],
    })


def test_fully_explained_gap_does_not_trigger_question_generation():
    state = start("이미 설명된 기록", covered=["R1", "R2"])
    assert state["candidates"] == []
    assert state["turns"] == []
    assert "pendingJudgment" not in state
    assert json.loads(mcp.check_decision_coverage(state["sessionId"]))["coverage"]["passed"]


def test_one_answer_can_eliminate_a_differently_worded_second_question():
    state = start("만료 임박 예외", "법무 검토 전 승인")
    state = submit(state, QUESTION)
    answer = "만료가 임박해도 검토가 끝나기 전에는 무조건 보류해요."
    state = json.loads(mcp.answer_extraction(state["sessionId"], answer))
    state = submit(state, {
        "claim": "만료 임박도 예외 없이 검토 전 보류",
        "applies_when": ["법무 검토 미완료"],
        "does_not_apply_when": [],
        "signals": ["검토 상태"],
        "action": "보류",
        "novice_mistake": "",
        "procedure_step": "1",
    })
    state = submit(state, {
        "ready": True, "faithful": True, "gaps": [], "contradictions": [], "follow_up": "",
    })
    pending = state["pendingJudgment"]
    assert pending["task"] == "ask_question"
    context = json.loads(pending["user"])
    assert context["draft"] == DRAFT
    assert context["explicit_rules"] == ["계약 기간을 확인한다.", "법무 검토 상태 확인"]
    assert context["previous_answers"][0]["answer"] == answer
    assert context["known_units"][0]["action"] == "보류"
    state = submit(state, SKIP)
    assert state["currentTurnId"] is None
    assert len(state["turns"]) == 1
    assert state["interviewProgress"]["answeredQuestions"] == 1
    assert state["candidates"][1]["followUp"] == SKIP["reason"]
    assert state["units"][0]["status"] == "ready_for_approval"
    assert not json.loads(mcp.check_decision_coverage(state["sessionId"]))["coverage"]["passed"]
    assert not json.loads(mcp.resume_extraction(state["sessionId"])).get("pendingJudgment")


def test_same_action_does_not_spend_a_question_or_hide_the_next_decision():
    state = start("메모 형식", "만료 임박 예외", covered=["R1"])
    state = submit(state, {**QUESTION, "decision_options": ["보류", " 보류 "], "reason": "처리 동일"})
    assert json.loads(state["pendingJudgment"]["user"])["candidate"]["id"] == "G2"
    state = submit(state, QUESTION)
    assert state["currentTurnId"] == "T-1"
    assert state["turns"][0]["candidateId"] == "G2"
    assert state["interviewProgress"]["answeredQuestions"] == 0


def test_host_must_assess_impact_before_opening_a_draft_question():
    state = start("만료 임박 예외")
    with pytest.raises(ValueError, match="decision_options"):
        submit(state, {"question": "예시를 더 알려 주세요.", "evidence_ids": []})
    state = submit(state, SKIP)
    assert state["turns"] == []
    assert state["currentTurnId"] is None
    assert state["units"] == []


def test_author_stop_survives_uncovered_record_on_resume():
    state = submit(start("만료 임박 예외", ids=["R1"]), QUESTION)
    state = json.loads(mcp.answer_extraction(state["sessionId"], "그만"))
    resumed = json.loads(mcp.resume_extraction(state["sessionId"]))
    assert resumed["coverage"]["missingDecisionPoints"]
    assert not resumed["coverage"]["passed"]
    assert "pendingJudgment" not in resumed
    assert resumed["currentTurnId"] is None
    assert len(resumed["turns"]) == 1


def test_existing_domain_keeps_rules_supplied_in_conversation():
    rule = "만료가 임박해도 법무 검토 전에는 예외를 허용하지 않는다."
    session = json.loads(mcp.start_skill_extraction(
        "renewal", "갱신 할인", domain="renewal_quotes", draft_markdown=DRAFT,
        explicit_rules_json=json.dumps([rule]),
    ))
    rules = json.loads(session["pendingJudgment"]["user"])["explicit_rules"]
    assert rule in rules
    assert len(rules) > 1


def test_session_limit_applies_to_actual_questions_only():
    state = start("메모", "승인", "검토", "계약", "할인")
    state = submit(state, SKIP)
    for index in range(3):
        state = submit(state, {**QUESTION, "question": f"{index}번 상황에서 바로 승인하나요?"})
        assert state["currentTurnId"] == f"T-{index + 1}"
        state = json.loads(mcp.answer_extraction(state["sessionId"], "패스"))
    assert state["currentTurnId"] is None
    assert state["interviewProgress"]["answeredQuestions"] == 3
    assert state["interviewStopped"] is True
    assert "pendingJudgment" not in state
