import json

import pytest

from tacit_harness import mcp_server as mcp
from tacit_harness import store
from tacit_harness.agent import handle
from tacit_harness.cases import get_plan, prepare_evaluation
from tacit_harness.evaluation import paired_report
from tacit_harness.llm import ScriptedModel
from tacit_harness.scenarios import selection_only

DRAFT = """---
name: claim-review
description: 고객 보상 심사
---

## 절차

1. 장애 이력과 고객 등급을 확인한다.
2. SLA 충족 여부로 보상을 결정한다.
"""
SPEC = {"actions": ["accept", "reject"], "inputFields": ["required"],
        "approvalActions": ["accept"], "timeField": "year", "cutoff": 2026,
        "policyVersion": "v1", "minPerAction": 1}
RECORDS = [
    {"id": f"row-{i}", "entity": f"entity-{i}", "year": 2025 if i < 2 else 2026,
     "inputs": {"required": bool(i % 2), "memo": "SECRET"}, "memo": "discovery" if i < 2 else "PRIVATE",
     "outcome": "accept" if i % 2 else "reject"}
    for i in range(4)
]


@pytest.fixture(autouse=True)
def local_state(monkeypatch, tmp_path):
    monkeypatch.delenv("HARNESS_STATE_BUCKET", raising=False)
    monkeypatch.setattr(store, "LOCAL_DIR", tmp_path)


def submit(state, **result):
    return json.loads(mcp.submit_judgment(state["sessionId"], json.dumps(result)))


def task(state, name):
    pending = state["pendingJudgment"]
    assert pending["task"] == name
    assert not {"resumeState", "resumeAction", "judgmentInbox"} & state.keys()
    return json.loads(pending["user"])


def predict(state, name, decision):
    payload = task(state, name)
    return submit(state, predictions=[{"case": c["case"], "decision": decision} for c in payload["cases"]])


def review(state, gaps=()):
    payload = task(state, "review_draft")
    ids = [r["id"] for r in payload["evidence"]]
    return submit(state, sufficient_without_tacit=not gaps, explicit_rules=[],
                  covered_evidence_ids=[] if gaps else ids, summary="", inferred_units=[],
                  gaps=[{"id": g, "title": g, "why": g, "evidence_ids": ids,
                         "priority": "high", "needs_cross_check": False} for g in gaps])


def start(domain="", gaps=()):
    plan = json.loads(mcp.prepare_evaluation(DRAFT, domain))
    state = json.loads(mcp.start_skill_extraction("claim-review", "심사", plan_id=plan["planId"]))
    if plan["discoveryCount"]:
        state = predict(state, "predict_discovery", plan["decisionSpec"]["actions"][0])
    return plan, review(state, gaps)


def proposal(cid, sid="DOC", question="일반 고객의 세 번째 장애를 어떻게 처리하나요?"):
    return {"candidate_id": cid, "scenario_id": sid, "question": question,
            "hypotheses": ["고객 등급", "반복 횟수"], "actions": ["반려", "검토 요청"]}


def test_claim_counterfactual_replaces_two_questions_then_compares():
    plan, state = start("claim_review", ["G1", "G2"])
    assert (plan["discoveryCount"], plan["evaluationCount"]) == (3, 1)
    assert "C-104" not in json.dumps(state)
    payload = task(state, "propose_scenarios")
    variant = next(s for s in payload["variants"] if s["inputs"] == {"segment": "standard", "repeatIncidents": 3})
    assert variant["changedField"] == "segment"
    preferred = proposal("G2", variant["id"])
    preferred.update(hypotheses=["등급", "계약", "장애"], actions=["반려", "반려", "검토 요청"])
    state = submit(state, proposals=[proposal("G1"), preferred], resolved_ids=[])
    turn = state["turns"][0]
    assert turn["candidateId"] == "G2"
    assert turn["scenario"]["separatedPairs"] == 2
    assert turn["scenario"]["decisionOptions"] == ["반려", "검토 요청"]
    assert not turn["evidence"] and "outcome" not in json.dumps(turn)
    sid = state["sessionId"]
    state = json.loads(mcp.answer_extraction(sid, "고객 등급과 관계없이 세 번째면 검토 요청합니다."))
    assert task(state, "compile_unit")["evidence"] == []
    state = submit(state, claim="세 번째 장애는 검토 요청한다.", applies_when=["세 번째 장애"],
                   does_not_apply_when=[], signals=["반복 횟수"], action="검토 요청",
                   novice_mistake="", procedure_step="2")
    state = submit(state, ready=True, faithful=True, gaps=[], contradictions=[], follow_up="")
    assert task(state, "propose_scenarios")["previous_answers"][0]["answer"].startswith("고객 등급")
    state = submit(state, proposals=[], resolved_ids=["G1"])
    assert state["currentTurnId"] is None and len(state["turns"]) == 1
    assert "KU-G2" not in json.loads(mcp.preview_business_skill(sid))["markdown"]
    mcp.approve_extraction(sid, '["KU-G2"]')
    mcp.confirm_skill_identity(sid, "claim-review", "고객 보상 심사")
    state = json.loads(mcp.compare_skill_versions(sid, plan["planId"]))
    assert "KU-G2" not in task(state, "compare_baseline")["skill_document"]
    state = predict(state, "compare_baseline", "compensated")
    assert "KU-G2" in task(state, "compare_enhanced")["skill_document"]
    state = predict(state, "compare_enhanced", "rejected")
    assert state["comparison"]["improved"] == 1
    assert state["comparison"]["status"] == "review_only"
    assert not state["replay"]["passed"]
    assert state["comparison"]["execution"] == "same_host"
    assert "KU-G2" in json.loads(mcp.preview_business_skill(sid))["markdown"]
    with pytest.raises(ValueError):
        mcp.confirm_skill_usable(sid, True)


def test_renewal_replay_reports_false_approvals_even_at_high_agreement():
    plan, state = start("renewal_quotes")
    assert (plan["discoveryCount"], plan["evaluationCount"]) == (21, 26)
    assert plan["excluded"] == {"returningEntity": 11, "unmappedOutcome": 2}
    assert "Q-2026-" not in json.dumps(state)
    assert not state["turns"]
    sid = state["sessionId"]
    mcp.confirm_skill_identity(sid, "renewal", "갱신")
    state = json.loads(mcp.compare_skill_versions(sid, plan["planId"]))
    payload = task(state, "compare_baseline")
    assert len(payload["cases"]) == 26
    for row in payload["cases"]:
        assert set(row["inputs"]) == set(plan["decisionSpec"]["inputFields"])
        assert not {"memo", "outcome", "customerId", "finalDiscountPct"} & row["inputs"].keys()
    state = predict(state, "compare_baseline", "approved_discount")
    state = predict(state, "compare_enhanced", "approved_discount")
    report = state["comparison"]
    assert report["enhanced"]["matched"] == 24
    assert report["enhanced"]["falseApprovals"] == {"count": 2, "total": 2}
    assert report["bothMissed"] == 2 and report["deltaPercentagePoints"] == 0
    assert not state["replay"]["passed"]
    assert "comparison" not in json.loads(mcp.confirm_skill_identity(sid, "renewal", "이름 변경"))


def test_documents_only_preview_no_fake_outcomes_or_release():
    plan, state = start()
    sid = state["sessionId"]
    assert state["quotes"] == [] and state["turns"] == []
    mcp.confirm_skill_identity(sid, "claim-review", "고객 보상 심사")
    state = json.loads(mcp.compare_skill_versions(sid, plan["planId"]))
    assert state["comparison"]["status"] == "unmeasured"
    assert state["comparison"]["deltaPercentagePoints"] is None
    assert state["comparison"]["baseline"]["agreement"] is None
    assert json.loads(mcp.preview_business_skill(sid))["status"] == "review_only"
    assert "evaluationPlan" in json.loads(mcp.get_extraction(sid))
    with pytest.raises(ValueError):
        mcp.draft_business_skill(sid)
    with pytest.raises(ValueError):
        mcp.set_holdout_cases(sid, "[]")


def test_scenarios_can_skip_invalid_or_repeated_decisions():
    _, state = start(gaps=["G1", "G2"])
    invalid = proposal("G1", "S99")
    same = {**proposal("G1"), "actions": ["승인", " 승인 "]}
    state = submit(state, proposals=[invalid, same, proposal("G2")], resolved_ids=[])
    assert state["turns"][0]["candidateId"] == "G2"
    state = json.loads(mcp.answer_extraction(state["sessionId"], "패스"))
    state = submit(state, proposals=[proposal("G1")], resolved_ids=[])
    assert not state["currentTurnId"] and len(state["turns"]) == 1


def test_plan_is_bound_and_private():
    plan = prepare_evaluation(DRAFT, records=RECORDS, decision_spec=SPEC)
    pid = plan["planId"]
    with pytest.raises(ValueError):
        mcp.get_extraction("plans/" + pid)
    with pytest.raises(ValueError):
        mcp.start_skill_extraction("work", "심사", plan_id=pid, draft_markdown="바뀐 초안")
    with pytest.raises(ValueError):
        mcp.start_skill_extraction("work", "심사", plan_id=pid, domain="claim_review")
    session = mcp.start_skill_extraction("work", "심사", plan_id=pid)
    assert not any(k in session for k in ["PRIVATE", "SECRET", "row-2", "expected", "entity-2"])
    state = review(predict(json.loads(session), "predict_discovery", "reject"))
    assert "PRIVATE" not in json.dumps(state)
    with pytest.raises(ValueError):
        mcp.compare_skill_versions(state["sessionId"], "other")


def test_group_links_and_missing_inputs_are_not_scored():
    records = [*RECORDS, {"id": "again", "entity": "new", "parentId": "row-0",
                          "year": 2026, "inputs": {"required": True}, "outcome": "accept"},
               {"id": "missing", "entity": "new2", "year": 2026, "memo": "accept", "outcome": "accept"}]
    summary = prepare_evaluation(DRAFT, records=records, decision_spec=SPEC)
    assert summary["excluded"] == {"returningEntity": 1, "missingInputs": 1}
    assert len(get_plan(summary["planId"])["cases"]) == 2
    with pytest.raises(ValueError):
        prepare_evaluation(DRAFT, records=records, decision_spec={**SPEC, "inputFields": ["memo"]})


def test_paired_report_on_twenty_cases():
    result = paired_report(["accept"]*20, ["accept"]*14 + ["reject"]*6,
                           ["accept"]*13 + [None] + ["accept"]*4 + ["reject"]*2, SPEC)
    assert result["improved"] == 4 and result["regressed"] == 1
    assert result["deltaPercentagePoints"] == 15
    assert result["enhanced"]["failures"] == 1


def test_isolated_runs_preserve_author_gate_and_document_identity():
    plan = prepare_evaluation(DRAFT, records=RECORDS, decision_spec=SPEC)
    pid = plan["planId"]
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=pid))
    state = review(predict(state, "predict_discovery", "accept"))
    sid = state["sessionId"]
    mcp.confirm_skill_identity(sid, "work", "심사")

    def respond(system, user, schema):
        request = json.loads(user)
        assert "PRIVATE" not in user and "expected" not in user and "outcome" not in user
        return {"predictions": [{"case": r["case"], "decision": "accept" if r["inputs"]["required"]
                                else "reject"} for r in request["cases"]]}
    model = ScriptedModel(respond)
    result = handle({"action": "compare", "session_id": sid, "plan_id": pid}, model)
    assert result["comparison"]["status"] == "awaiting_author"
    assert len(model.calls) == 2
    with pytest.raises(ValueError):
        mcp.draft_business_skill(sid)
    mcp.confirm_skill_usable(sid, True)
    final = json.loads(mcp.draft_business_skill(sid))
    assert final["skillDraft"] == json.loads(model.calls[1]["user"])["skill_document"]
    changed = json.loads(mcp.confirm_skill_identity(sid, "work", "설명 변경"))
    assert not changed.get("authorUsable") and "skillDraft" not in changed
    rerun = handle({"action": "compare", "session_id": sid, "plan_id": pid}, model)
    assert "regression_only" in rerun["comparison"]["blockers"]


@pytest.mark.parametrize("choice", ["②", "검토 요청", "추가 정보 확인"])
def test_choice_is_not_promoted_to_a_general_rule(choice):
    _, state = start(gaps=["G1", "G2"])
    state = submit(state, proposals=[proposal("G1")], resolved_ids=[])
    sid = state["sessionId"]
    state = json.loads(mcp.answer_extraction(sid, choice, "T-1"))
    assert task(state, "propose_scenarios")["previous_answers"][0]["answer"] == choice
    state = submit(state, proposals=[proposal("G2", question="전략 고객이라면 어떤 처리인가요?")], resolved_ids=[])
    assert state["currentTurnId"] == "T-2" and not state["units"]
    assert state["turns"][0]["caseOnly"]
    with pytest.raises(ValueError, match="turn_id"):
        mcp.answer_extraction(sid, choice, "T-1")
    state = json.loads(mcp.answer_extraction(sid, "그만", "T-2"))
    assert not state["currentTurnId"]
    assert json.loads(mcp.resume_extraction(sid))["interviewStopped"]


def test_plan_interview_ends_after_three_decisions():
    _, state = start(gaps=["G1", "G2", "G3", "G4"])
    for i, condition in enumerate(["단일 장애", "반복 장애", "SLA 위반"], 1):
        state = submit(state, proposals=[proposal(f"G{i}", question=condition + "이면 어떻게 처리하나요?")],
                       resolved_ids=[])
        state = json.loads(mcp.answer_extraction(state["sessionId"], "패스", state["currentTurnId"]))
    assert len(state["turns"]) == 3 and state["interviewStopped"]
    assert "pendingJudgment" not in state


def test_percentage_in_option_is_not_an_option_number():
    scenario = {"decisionOptions": ["12% 할인 승인", "조건 변경"]}
    assert selection_only("12% 할인 승인", scenario)
    assert selection_only("① 12% 할인 승인", scenario)
    assert selection_only("1. 12% 할인 승인", scenario)
    assert not selection_only("112% 할인 승인", scenario)
    assert not selection_only("12% 할인 승인, 예외 이력이 없을 때만", scenario)


def test_stdio_plan_tools(tmp_path):
    import asyncio
    import sys
    from pathlib import Path
    from mcp import Client, StdioServerParameters

    async def smoke():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-c", "from pathlib import Path; from tacit_harness import store, mcp_server; "
                  f"store.LOCAL_DIR = Path({str(tmp_path)!r}); mcp_server.main()"],
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        )
        async with Client(server) as client:
            async def call(tool, **args):
                result = await client.call_tool(tool, args)
                assert not result.is_error, result.content
                return json.loads(result.content[0].text)

            tools = {t.name for t in (await client.list_tools()).tools}
            assert {"prepare_evaluation", "compare_skill_versions", "preview_business_skill"} <= tools
            for domain, count in (("claim_review", 1), ("renewal_quotes", 26)):
                plan = await call("prepare_evaluation", draft_markdown=DRAFT, domain=domain)
                state = await call("start_skill_extraction", plan_id=plan["planId"],
                                   skill_name="sample", work_title="심사")
                sid = state["sessionId"]
                while "pendingJudgment" in state:
                    payload = json.loads(state["pendingJudgment"]["user"])
                    if payload["task"] == "review_draft":
                        answer = dict(sufficient_without_tacit=True, explicit_rules=[], summary="",
                                      covered_evidence_ids=[r["id"] for r in payload["evidence"]],
                                      inferred_units=[], gaps=[])
                    else:
                        answer = {"predictions": [{"case": r["case"], "decision": payload["actions"][0]}
                                                  for r in payload["cases"]]}
                    state = await call("submit_judgment", session_id=sid, result_json=json.dumps(answer))
                    if "pendingJudgment" not in state and "comparison" not in state:
                        await call("confirm_skill_identity", session_id=sid, skill_name="sample", description="심사")
                        state = await call("compare_skill_versions", session_id=sid, plan_id=plan["planId"])
                preview = await call("preview_business_skill", session_id=sid)
                assert preview["evaluation"]["total"] == count
                assert preview["evaluation"]["status"] == "review_only"

    asyncio.run(smoke())


def test_missing_or_duplicate_predictions_count_as_failures():
    plan, state = start("renewal_quotes")
    sid = state["sessionId"]
    mcp.confirm_skill_identity(sid, "renewal", "갱신")
    state = json.loads(mcp.compare_skill_versions(sid, plan["planId"]))
    state = submit(state, predictions=[])
    state = submit(state, predictions=[{"case": 0, "decision": "approved_discount"}] * 2)
    report = state["comparison"]
    assert report["total"] == 26
    assert report["baseline"]["failures"] == report["enhanced"]["failures"] == 26
    assert report["enhanced"]["agreement"] == 0
    assert "execution_failure" in report["blockers"]
    assert not state["replay"]["passed"]
    cached = json.loads(mcp.compare_skill_versions(sid, plan["planId"]))
    assert cached["comparison"] == report
    assert len(get_plan(plan["planId"])["runs"]) == 1


def test_no_raw_memo_promotion_or_invented_doc_threshold():
    plan = prepare_evaluation(DRAFT, records=[{"id": "only", "entity": "one", "memo": "사후 메모"}])
    assert plan["discoveryCount"] == 1 and plan["evaluationCount"] == 0
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"]))
    assert task(state, "review_draft")["evidence"][0]["inputs"] == {}
    state = review(state, ["G1"])
    state = submit(state, proposals=[proposal("G1", question="장애가 99회 발생하면 어떻게 하나요?")],
                   resolved_ids=[])
    assert state["turns"] == []
    assert state["candidates"][0]["status"] == "held"
