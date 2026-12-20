import json
from datetime import datetime, timezone
from io import BytesIO

import pytest

from tacit_harness import mcp_server as mcp
from tacit_harness import shadow, sources, store
from tacit_harness.agent import handle
from tacit_harness.cases import get_plan, prepare_evaluation
from tacit_harness.evaluation import version_report
from tacit_harness.llm import ScriptedModel
from test_planned_evaluation import DRAFT, SPEC, RECORDS, review, start, submit, task, proposal, predict


@pytest.fixture(autouse=True)
def local(monkeypatch, tmp_path):
    monkeypatch.delenv("HARNESS_STATE_BUCKET", raising=False)
    monkeypatch.delenv("HARNESS_SOURCES_FILE", raising=False)
    monkeypatch.setattr(store, "LOCAL_DIR", tmp_path / "state")


def test_same_gap_only_when_remaining_explanations_disagree():
    _, state = start("claim_review", ["G1"])
    variants = task(state, "propose_scenarios")["variants"]
    first = variants[0]
    second = next(v for v in variants if v["id"] == "R-" + first["source"])
    item = dict(proposal("G1", first["id"]), hypotheses=["등급", "반복", "계약"],
                actions=["승인", "승인", "반려"], source_actions=["compensated", "rejected", "compensated"])
    state = submit(state, proposals=[item], resolved_ids=[])
    sid = state["sessionId"]
    state = json.loads(mcp.answer_extraction(sid, "①", "T-1"))
    followup = task(state, "propose_scenarios")
    surviving = followup["remaining_hypotheses"]["G1"]
    assert {h["name"] for h in surviving} == {"등급", "반복"}
    assert all(h["supportedBy"] == ["T-1"] and h["historicalEvidence"] for h in surviving)
    assert not state["units"]
    valid = dict(proposal("G1", second["id"], "고객 등급만 달라지면 어떤 처리인가요?"),
                 hypotheses=["등급", "반복"], actions=["반려", "승인"])
    invalid = [dict(valid, scenario_id=first["id"], question="반복?"),
               dict(valid, hypotheses=["등급", "계약"], question="탈락?"),
               dict(valid, actions=["승인", "승인"], question="동일?")]
    state = submit(state, proposals=invalid+[valid], resolved_ids=[])
    assert state["turns"][-1]["question"] == valid["question"]
    assert state["hypotheses"]["G1"]["계약"]["contradictedBy"] == ["T-1"]
    state = json.loads(mcp.answer_extraction(sid, "반려", "T-2"))
    compile_task = task(state, "compile_unit")
    assert [h["name"] for h in compile_task["remaining_hypotheses"]] == ["등급"]
    assert [t["selectedAction"] for t in compile_task["turns"]] == ["승인", "반려"]
    state = submit(state, claim="등급 확인", applies_when=["일반"], does_not_apply_when=[],
                   signals=["등급"], action="반려", novice_mistake="", procedure_step="2")
    state = submit(state, ready=True, faithful=True, gaps=[], contradictions=[], follow_up="")
    assert state["units"][0]["status"] == "ready_for_approval"
    assert state["ruleEvidence"][0]["turnIds"] == ["T-1", "T-2"]
    assert "KU-G1" not in json.loads(mcp.preview_business_skill(sid))["markdown"]


def test_lookup_needs_are_hypotheses_not_outcomes():
    plan = prepare_evaluation(DRAFT)
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"]))
    needs = [{"field": "등급", "source": src, "when": "검토 시", "evidence_ids": []}
             for src in ["고객 등급", "없는 출처"]]
    state = submit(state, sufficient_without_tacit=False, explicit_rules=[], covered_evidence_ids=[],
                   summary="", inferred_units=[], information_needs=needs,
                   gaps=[dict(id="G1", title="등급", why="조회", evidence_ids=[],
                              priority="high", needs_cross_check=False)])
    assert task(state, "propose_scenarios")["information_needs"] == [{**needs[0], "status": "hypothesis"}]
    state = submit(state, proposals=[proposal("G1")], resolved_ids=[])
    state = json.loads(mcp.answer_extraction(state["sessionId"], "추가 정보 확인"))
    assert state["informationNeeds"][-1]["status"] == "unspecified"
    assert not state["units"] and not state["currentTurnId"]
    assert state["candidates"][0]["status"] == "held"


def test_document_followup_needs_a_new_grounded_condition():
    _, state = start(gaps=["G1"])
    item = dict(proposal("G1"), hypotheses=["등급", "SLA", "계약"], actions=["승인", "승인", "반려"])
    state = submit(state, proposals=[item], resolved_ids=[])
    state = json.loads(mcp.answer_extraction(state["sessionId"], "승인"))
    valid = dict(proposal("G1", question="SLA 충족 여부가 불명이라면요?"),
                 hypotheses=["등급", "SLA"], document_condition="SLA 충족 여부")
    state = submit(state, proposals=[dict(valid, document_condition="없는 근거", question="없는 근거?"),
                                    valid], resolved_ids=[])
    assert state["turns"][-1]["question"] == valid["question"]


def test_renewal_quality_and_independent_error_accounting():
    profile = prepare_evaluation(DRAFT, "renewal_quotes")["inputProfile"]
    assert (profile["largestGroup"], profile["distinct"], profile["duplicates"]) == (23, 4, 22)
    assert profile["duplicateShare"] == pytest.approx(22/26)
    assert set(profile["uncoveredSlices"]) == {"strategic", "competitorQuote", "atApprovalBoundary"}
    assert "distinctByAction" not in profile
    rows = [{"inputs": {"x": i}, "expected": e} for i, e in
            [(1, "accept")]*23+[(2, "reject"), (3, "reject"), (4, "accept")]]
    abstain = "insufficient_information"
    enhanced = ["accept"]*24 + [abstain]*2
    report = version_report(rows, dict(V0=[abstain]*26, V1=enhanced, V2=enhanced), SPEC,
                            dict(V0="a", V1="b", V2="b"))
    assert report["regressed"] == 0 and report["abstentionToFalseApproval"] == 1
    assert report["versions"]["V2"]["distinctAgreement"] == 0.25
    assert report["contributions"]["records"]["newFalseApprovals"] == 1
    assert report["contributions"]["interview"]["deltaPercentagePoints"] == 0
    assert not report["contributions"]["interview"]["changed"]


def test_full_three_pass_mcp_and_reported_rules():
    plan = prepare_evaluation(DRAFT, records=RECORDS, decision_spec=SPEC)
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"]))
    sid = state["sessionId"]
    state = predict(state, "predict_discovery", "reject")
    unit = dict(claim="등급 확인", applies_when=["일반"], does_not_apply_when=[],
                signals=["등급"], action="반려", novice_mistake="", procedure_step="2")
    state = submit(state, sufficient_without_tacit=False, explicit_rules=[], covered_evidence_ids=[],
                   summary="", inferred_units=[dict(unit, id="I1", title="등급", evidence_ids=["row-0"])],
                   gaps=[dict(id="G1", title="반복", why="장애", evidence_ids=["row-1"],
                              priority="high", needs_cross_check=False)])
    state = submit(state, proposals=[proposal("G1")], resolved_ids=[])
    state = json.loads(mcp.answer_extraction(sid, "세 번째 장애부터는 검토 요청합니다."))
    state = submit(state, **dict(unit, claim="반복 장애", applies_when=["세 번째"], action="검토 요청"))
    submit(state, ready=True, faithful=True, gaps=[], contradictions=[], follow_up="")
    mcp.approve_extraction(sid, '["KU-I1","KU-G1"]')
    mcp.confirm_skill_identity(sid, "work", "심사")
    state = json.loads(mcp.compare_skill_versions(sid, plan["planId"]))
    for label, included, decisions in [
        ("baseline", [], ["insufficient_information"]*2),
        ("inferred", ["KU-I1"], ["reject"]*2),
        ("enhanced", ["KU-I1", "KU-G1"], ["reject", "accept"]),
    ]:
        payload = task(state, "compare_" + label)
        assert [uid for uid in ("KU-I1", "KU-G1") if uid in payload["skill_document"]] == included
        assert "PRIVATE" not in json.dumps(payload) and "expected" not in json.dumps(payload)
        state = submit(state, predictions=[dict(case=i, decision=d, applied_unit_ids=included[i:i+1])
                                           for i, d in enumerate(decisions)])
    assert [x["matched"] for x in state["comparison"]["versions"].values()] == [0, 1, 2]
    assert all(c["deltaPercentagePoints"] == 50 for c in state["comparison"]["contributions"].values())
    assert [u["origin"] for u in state["ruleEvidence"]] == ["records", "interview"]
    assert all(u["reportedUses"] == u["matched"] == 1 for u in state["ruleEvidence"])
    assert state["comparison"]["status"] == "review_only"


def setup_source(tmp_path, monkeypatch):
    policy = tmp_path / "policy.md"
    policy.write_text("현재 승인 절차를 확인한다.")
    events = tmp_path / "live.jsonl"
    history = tmp_path / "history.json"
    history.write_text(json.dumps([{**r, "availableAt": "2025-01-01T09:00:00Z",
                                    "decidedAt": "2025-01-01T10:00:00Z", "policyVersion": "v1"}
                                   for r in RECORDS]))
    manifest = tmp_path / "sources.json"
    manifest.write_text(json.dumps({"claims": {"records": str(history), "decisionSpec": SPEC,
                                              "policyDocuments": [str(policy)], "shadowEvents": str(events)}}))
    monkeypatch.setenv("HARNESS_SOURCES_FILE", str(manifest))
    return history, events


def test_server_config_only_and_temporal_checks(tmp_path, monkeypatch):
    history, _ = setup_source(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        mcp.prepare_evaluation(DRAFT, source_ref=str(history))
    with pytest.raises(ValueError):
        mcp.prepare_evaluation(DRAFT, domain="claim_review", source_ref="claims")
    plan = json.loads(mcp.prepare_evaluation(DRAFT, source_ref="claims"))
    assert "현재 승인 절차" in get_plan(plan["planId"])["draft"]
    assert str(tmp_path) not in json.dumps(plan)
    session = mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"])
    assert all(s not in session for s in ("SECRET", "PRIVATE", "row-2"))
    assert all(not row["memo"] for row in json.loads(session)["pack"]["evidence"])
    records = json.loads(history.read_text())
    records[0]["availableAt"] = records[0]["decidedAt"]
    history.write_text(json.dumps(records))
    with pytest.raises(ValueError, match="판정 전"):
        mcp.prepare_evaluation(DRAFT, source_ref="claims")


def test_s3_only_reads_named_object(monkeypatch):
    class Reader:
        def get_object(self, **params):
            assert params == {"Bucket": "example", "Key": "record/snapshot"}
            return {"Body": BytesIO(b'{"id": 1}\n{"id": 2}\n')}
    monkeypatch.setattr(sources.boto3, "client", lambda service: Reader())
    assert sources.read_rows("s3://example/record/snapshot") == [{"id": 1}, {"id": 2}]


def test_shadow_observes_once_and_excludes_late_outcomes(tmp_path, monkeypatch):
    _, events = setup_source(tmp_path, monkeypatch)
    plan = json.loads(mcp.prepare_evaluation(DRAFT, source_ref="claims"))
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"]))
    sid = state["sessionId"]
    review(predict(state, "predict_discovery", "reject"))
    mcp.confirm_skill_identity(sid, "work", "심사")

    def respond(system, user, schema):
        assert all(s not in user for s in ("expected", "outcome", "SECRET", "PRIVATE", "live-"))
        return {"predictions": [{"case": r["case"], "decision": "accept" if r["inputs"]["required"]
                                 else "reject"} for r in json.loads(user)["cases"]]}

    model = ScriptedModel(respond)
    handle({"action": "compare", "session_id": sid, "plan_id": plan["planId"]}, model)
    with pytest.raises(ValueError, match="사용 확인"):
        mcp.observe_shadow(sid)
    mcp.confirm_skill_usable(sid, True)
    before = store.load_state(sid)
    clock = [datetime(2026, 1, 1, 9, tzinfo=timezone.utc)]
    monkeypatch.setattr(shadow, "_now", lambda: clock[0])
    monkeypatch.setattr(shadow, "BedrockModel", lambda: model)
    event = {"id": "live-a", "inputs": {"required": True, "outcome": "SECRET"},
             "policyVersion": "v1", "availableAt": "2026-01-01T08:00:00Z"}
    late = dict(event, id="live-b", outcome="reject", decidedAt="2026-01-01T08:30:00Z")
    second = dict(event, id="live-c")
    events.write_text(json.dumps([event, late, second]))
    first = json.loads(mcp.observe_shadow(sid))
    assert (first["pending"], first["newPredictions"], first["late"]) == (2, 2, 1)
    assert first["comparison"]["total"] == 0 and "live-" not in json.dumps(first)
    calls = len(model.calls)
    assert json.loads(mcp.observe_shadow(sid))["newPredictions"] == 0
    clock[0] = datetime(2026, 1, 1, 11, tzinfo=timezone.utc)
    decided = dict(event, outcome="reject", decidedAt="2026-01-01T10:00:00Z")
    text = json.dumps([decided, late, dict(late, id="live-c")])
    events.write_text(text)
    report = json.loads(mcp.observe_shadow(sid))
    assert report["comparison"]["total"] == 1 and report["late"] == 2
    assert report["comparison"]["enhanced"]["falseApprovals"]["count"] == 1
    assert len(model.calls) == calls and events.read_text() == text
    assert before == store.load_state(sid)
    events.write_text(json.dumps([dict(decided, inputs={"required": False})]))
    with pytest.raises(ValueError, match="원본 입력"):
        mcp.observe_shadow(sid)
    events.write_text(json.dumps([decided, decided]))
    with pytest.raises(ValueError, match="중복"):
        mcp.observe_shadow(sid)


def test_conflicts_and_action_minimum_use_distinct_inputs():
    rows = [dict(inputs={"a": False}, expected=action) for action in ["accept", "reject", "reject"]]
    report = version_report(rows, {v: ["accept", "reject", "reject"] for v in ("V0", "V1", "V2")},
                            SPEC, dict(V0="a", V1="b", V2="c"))
    assert report["inputProfile"]["distinctByAction"] == {"accept": 1, "reject": 1}
    assert report["inputProfile"]["conflictingGroups"] == 1
    assert report["enhanced"]["inconsistentGroups"] == 1


@pytest.mark.parametrize("diverge", [True, False])
def test_renewal_12_percent_only_reasks_when_explanations_diverge(diverge):
    _, state = start("renewal_quotes", ["G1"])
    variants = task(state, "propose_scenarios")["variants"]
    first = next(v for v in variants if v["changedField"] == "competitorQuoteAttached"
                 and v["inputs"]["requestedDiscountPct"] == 12 and not v["inputs"]["competitorQuoteAttached"])
    second = next(v for v in variants if v["id"] == "R-" + first["source"])
    assumptions = ["견적 유무와 무관하게 승인", "경쟁 견적 첨부 시 조건 변경", "경쟁 견적 없으면 반려"]
    approve = "12% 할인 승인"
    item = dict(proposal("G1", first["id"], "경쟁 견적 없이 12% 할인을 요청하면 어떻게 처리하나요?"),
                hypotheses=assumptions, actions=[approve, approve, "할인 요청 반려"])
    state = submit(state, proposals=[item], resolved_ids=[])
    state = json.loads(mcp.answer_extraction(state["sessionId"], approve, "T-1"))
    survivors = task(state, "propose_scenarios")["remaining_hypotheses"]["G1"]
    assert [h["name"] for h in survivors] == assumptions[:2]
    followup = dict(proposal("G1", second["id"], "경쟁 견적이 첨부됐다면 어떻게 처리하나요?"),
                    hypotheses=assumptions[:2], actions=[approve, "조건 변경" if diverge else approve])
    state = submit(state, proposals=[followup], resolved_ids=[])
    assert state["currentTurnId"] == ("T-2" if diverge else None)
    assert not state["units"] and state["turns"][0]["caseOnly"]
    if diverge:
        assert state["turns"][-1]["scenario"]["inputs"] == {**first["inputs"], "competitorQuoteAttached": True}
    else:
        assert state["candidates"][0]["status"] == "held"


def test_discovery_conflicts_do_not_use_held_out_labels():
    rows = [*RECORDS, dict(RECORDS[0], id="prior-conflict", outcome="accept", entity="new")]
    plan = prepare_evaluation(DRAFT, records=rows, decision_spec=SPEC)
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"]))
    payload = task(predict(state, "predict_discovery", "accept"), "review_draft")
    context = payload["discovery"]
    assert context["sameInputsDifferentDecisions"] == [["row-0", "prior-conflict"]]
    assert context["unmentionedFieldNames"] == ["required"]
    assert "row-2" not in json.dumps(payload) and "PRIVATE" not in json.dumps(payload)


def test_missing_slices_and_repeated_actions_block_even_a_perfect_run():
    rows = RECORDS + [dict(RECORDS[2], id="repeat", entity="other")]
    spec = {**SPEC, "minPerAction": 2, "coverageSlices": {"missing": {"required": "unseen"}}}
    plan = prepare_evaluation(DRAFT, records=rows, decision_spec=spec)
    state = json.loads(mcp.start_skill_extraction("work", "심사", plan_id=plan["planId"]))
    review(predict(state, "predict_discovery", "reject"))
    sid = state["sessionId"]
    mcp.confirm_skill_identity(sid, "work", "심사")
    model = ScriptedModel(lambda system, user, schema: {"predictions": [
        {"case": r["case"], "decision": "accept" if r["inputs"]["required"] else "reject"}
        for r in json.loads(user)["cases"]]})
    state = handle({"action": "compare", "session_id": sid, "plan_id": plan["planId"]}, model)
    assert state["replay"]["passed"]
    assert set(state["comparison"]["blockers"]) == {"insufficient_action_coverage", "missing_required_slices"}
