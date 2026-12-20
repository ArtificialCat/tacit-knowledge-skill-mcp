import json

import pytest

from tacit_harness.domain import pack_from_work
from tacit_harness.llm import ScriptedModel
from tacit_harness.skill_draft import draft_skill
from tacit_harness.sufficiency import (
    check_coverage,
    confirm_skill_identity,
    confirm_usable,
    evaluate_sufficiency,
    public_session_view,
    record_replay_case,
    run_replay,
    set_holdout_cases,
)


def covered_state() -> dict:
    return {
        "signals": [
            {
                "type": "outcome_diversity",
                "outcomes": {"compensated": ["C-1"], "rejected": ["C-2"]},
            }
        ],
        "candidates": [
            {"id": "K1", "status": "confirmed", "evidenceIds": ["C-1", "C-2"]},
        ],
        "units": [
            {
                "id": "KU-K1",
                "status": "approved",
                "claim": "반복 장애는 제한된 보상을 검토한다.",
                "appliesWhen": ["반복 장애"],
                "doesNotApplyWhen": [],
                "signals": ["반복"],
                "action": "한도 안에서 보상한다.",
                "noviceMistake": "전부 반려한다.",
            }
        ],
        "pack": {
            "id": "claim-review",
            "title": "클레임",
            "explicit_rules": [],
            "experts": [{"name": "작성자", "role": "primary"}],
            "evidence": [
                {"id": "C-1", "outcome": "compensated", "entity": "orbit", "memo": "반복"},
                {"id": "C-2", "outcome": "rejected", "entity": "naru", "memo": "정상"},
            ],
            "id_field": "id",
            "outcome_field": "outcome",
            "entity_field": "entity",
            "memo_field": "memo",
            "reason_field": None,
            "hidden_rules": [],
            "scripted_answers": {},
        },
        "evidence": [
            {"id": "C-1", "outcome": "compensated", "entity": "orbit", "memo": "반복"},
            {"id": "C-2", "outcome": "rejected", "entity": "naru", "memo": "정상"},
        ],
    }


def test_coverage_reports_held_candidates_without_failing_asked_records():
    state = covered_state()
    state["candidates"].append({"id": "K2", "status": "held", "evidenceIds": ["C-2"]})
    result = check_coverage(state)
    assert result["passed"] is True
    assert "K2" in result["heldCandidates"]


def test_coverage_fails_when_a_decision_point_was_not_examined():
    state = covered_state()
    state["candidates"][0]["evidenceIds"] = ["C-1"]
    result = check_coverage(state)
    assert result["passed"] is False
    assert "outcome:rejected" in result["missingDecisionPoints"]


HOLDOUT = [
    {
        "id": "H-2",
        "outcome": "rejected",
        "entity": "naru",
        "inputs": {"measurement": "SLA 안", "cause": "설정 오류"},
        "memo": "측정은 SLA 안이다. 담당자가 반려하기로 했다.",
    }
]


CONFIRMED_DESCRIPTION = "클레임 판단을 한다. /claim-review"


def with_holdout(state: dict) -> dict:
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    set_holdout_cases(pack, state, HOLDOUT)
    confirm_skill_identity(state, "claim-review", CONFIRMED_DESCRIPTION)
    return state


def test_replay_fails_when_rule_decision_differs_from_author():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    pack = pack_from_work(
        "claim-review",
        "클레임",
        state["evidence"],
    )
    model = ScriptedModel(
        lambda _system, _user, _schema: {"decision": "compensated", "rationale": "규칙 적용"}
    )
    run_replay(pack, model, state)
    confirm_usable(state, True)
    result = evaluate_sufficiency(state)
    assert result["replay"]["passed"] is False
    assert result["passed"] is False


def test_draft_requires_all_three_sufficiency_checks():
    state = covered_state()
    with pytest.raises(ValueError, match="세 기준"):
        draft_skill("claim-review", "클레임 판단을 한다. /claim-review", state)


def test_sufficiency_passes_only_after_coverage_replay_and_author():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    seen = {}

    def responder(_system, user, _schema):
        seen["user"] = user
        return {"decision": "rejected", "rationale": "정상 처리"}

    run_replay(pack, ScriptedModel(responder), state)
    payload = json.loads(seen["user"])
    assert "outcome" not in payload["evidence"]
    assert "memo" not in payload["evidence"]
    assert payload["evidence"]["inputs"]["measurement"] == "SLA 안"
    assert "담당자가 반려하기로 했다" not in seen["user"]
    assert "rules" not in payload
    assert "draft_rules" not in payload
    assert "반복 장애는 제한된 보상을 검토한다." in payload["skill_document"]
    confirm_usable(state, True)
    result = evaluate_sufficiency(state)
    assert result["passed"] is True
    markdown = draft_skill("claim-review", CONFIRMED_DESCRIPTION, state)
    assert "반복 장애는 제한된 보상을 검토한다." in markdown
    assert payload["skill_document"] == markdown
    assert "단계 " in markdown
    assert "담당자 에스컬레이션:" in markdown


def test_replay_rejects_records_used_in_extraction():
    state = covered_state()
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    with pytest.raises(ValueError, match="추출에 사용"):
        set_holdout_cases(pack, state, [state["evidence"][1]])
    with pytest.raises(ValueError, match="추출에 쓰지 않은"):
        record_replay_case(state, "C-2", "rejected")


def test_changed_replay_inputs_invalidate_a_previous_pass():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    run_replay(
        pack,
        ScriptedModel(lambda *_args: {"decision": "rejected", "rationale": "정상 처리"}),
        state,
    )
    confirm_usable(state, True)
    assert evaluate_sufficiency(state)["passed"] is True

    record_replay_case(state, "H-2", "compensated")
    assert state.get("authorUsable") is None
    with pytest.raises(ValueError, match="세 기준"):
        draft_skill("claim-review", CONFIRMED_DESCRIPTION, state)

    set_holdout_cases(
        pack,
        state,
        [{"id": "H-3", "outcome": "rejected", "entity": "mirae", "inputs": {"measurement": "SLA 안"}}],
    )
    with pytest.raises(ValueError, match="세 기준"):
        draft_skill("claim-review", CONFIRMED_DESCRIPTION, state)


def test_replay_rejects_unapproved_inferred_rules():
    state = with_holdout(covered_state())
    state["units"] = [
        {
            "id": "KU-I1",
            "status": "ready_for_approval",
            "inferred": True,
            "claim": "측정이 정상이면 반려한다.",
            "appliesWhen": ["측정이 정상"],
            "doesNotApplyWhen": [],
            "signals": ["측정"],
            "action": "반려한다.",
            "noviceMistake": "",
        }
    ]
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    with pytest.raises(ValueError, match="추론된 규칙"):
        run_replay(
            pack,
            ScriptedModel(lambda *_args: {"decision": "rejected", "rationale": "추론"}),
            state,
        )


def test_record_replay_case_uses_pack_id_field():
    state = covered_state()
    state["pack"]["id_field"] = "record_id"
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    set_holdout_cases(
        pack,
        state,
        [{"record_id": "H-9", "id": "H-9", "outcome": "rejected", "entity": "naru", "inputs": {"ok": True}}],
    )
    record_replay_case(state, "H-9", "rejected")
    assert state["replayCases"][0]["evidenceId"] == "H-9"


def test_public_session_view_hides_holdout_outcomes_and_expected_decisions():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    view = public_session_view(state)
    assert view["holdoutEvidence"] == [
        {"id": "H-2", "entity": "naru", "inputs": {"measurement": "SLA 안", "cause": "설정 오류"}}
    ]
    assert "outcome" not in view["holdoutEvidence"][0]
    assert "expectedDecision" not in view["replayCases"][0]
    assert state["holdoutEvidence"][0]["outcome"] == "rejected"


def test_replay_requires_confirmed_identity_and_matches_final_draft():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    seen = {}

    def responder(_system, user, _schema):
        seen["user"] = user
        return {"decision": "rejected", "rationale": "정상 처리"}

    run_replay(pack, ScriptedModel(responder), state)
    confirm_usable(state, True)
    markdown = draft_skill("", "", state)
    payload = json.loads(seen["user"])
    assert payload["skill_document"] == markdown
    assert "name: claim-review" in markdown
    assert CONFIRMED_DESCRIPTION in markdown
    assert state["verifiedSkillDocument"] == markdown


def test_changed_identity_after_replay_requires_reverification():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    run_replay(
        pack,
        ScriptedModel(lambda *_args: {"decision": "rejected", "rationale": "정상 처리"}),
        state,
    )
    confirm_usable(state, True)
    assert evaluate_sufficiency(state)["passed"] is True

    confirm_skill_identity(state, "claim-review", "다른 설명. /claim-review")
    assert state.get("authorUsable") is None
    with pytest.raises(ValueError, match="세 기준"):
        draft_skill("claim-review", "다른 설명. /claim-review", state)

    confirm_skill_identity(state, "claim-review", CONFIRMED_DESCRIPTION)
    run_replay(
        pack,
        ScriptedModel(lambda *_args: {"decision": "rejected", "rationale": "정상 처리"}),
        state,
    )
    confirm_usable(state, True)
    markdown = draft_skill("claim-review", CONFIRMED_DESCRIPTION, state)
    assert markdown == state["verifiedSkillDocument"]


def test_draft_rejects_identity_that_differs_from_confirmed_values():
    state = with_holdout(covered_state())
    record_replay_case(state, "H-2", "rejected")
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    run_replay(
        pack,
        ScriptedModel(lambda *_args: {"decision": "rejected", "rationale": "정상 처리"}),
        state,
    )
    confirm_usable(state, True)
    with pytest.raises(ValueError, match="확정된 스킬 설명"):
        draft_skill("claim-review", "나중에 바꾼 설명. /claim-review", state)
    markdown = draft_skill("", "", state)
    assert markdown == state["verifiedSkillDocument"]


def test_holdout_does_not_promote_raw_memo_to_inputs():
    state = covered_state()
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    with pytest.raises(ValueError, match="inputs"):
        set_holdout_cases(
            pack,
            state,
            [{"id": "H-2", "outcome": "rejected", "entity": "naru", "memo": "결과 rejected. 담당자가 반려하기로 했다."}],
        )


def test_replay_rejects_legacy_holdout_without_inputs():
    state = covered_state()
    confirm_skill_identity(state, "claim-review", CONFIRMED_DESCRIPTION)
    state["holdoutEvidence"] = [
        {"id": "H-2", "entity": "naru", "memo": "결과 rejected. 담당자가 반려하기로 했다.", "outcome": "rejected"}
    ]
    pack = pack_from_work("claim-review", "클레임", state["evidence"])
    with pytest.raises(ValueError, match="inputs"):
        run_replay(
            pack,
            ScriptedModel(lambda *_args: {"decision": "rejected", "rationale": "정상 처리"}),
            state,
        )


def test_public_session_view_hides_builtin_pack_evaluation_metadata():
    from tacit_harness.agent import handle
    from tacit_harness.mcp_server import _dump
    from tacit_harness.store import load_state

    state = handle(
        {
            "action": "start",
            "judge": "host",
            "mode": "live",
            "domain": "claim_review",
            "session_id": "pack-redact-1",
        }
    )
    view = public_session_view(state)
    dumped = json.loads(_dump({"action": "status", "session_id": "pack-redact-1"}))
    saved = load_state("pack-redact-1")
    hidden = "전략 고객의 반복 장애는 SLA 한도 안이어도 관계 회복을 위해 제한된 보상을 검토한다."

    assert "hidden_rules" not in view["pack"]
    assert "scripted_answers" not in view["pack"]
    assert "hidden_rules" not in view["resumeState"]["pack"]
    assert "scripted_answers" not in view["resumeState"]["pack"]
    assert "hidden_rules" not in dumped["pack"]
    assert "scripted_answers" not in dumped["pack"]
    assert "hidden_rules" not in dumped["resumeState"]["pack"]
    assert "scripted_answers" not in dumped["resumeState"]["pack"]
    assert saved["pack"]["hidden_rules"]
    assert saved["pack"]["scripted_answers"]
    assert saved["resumeState"]["pack"]["hidden_rules"]
    assert saved["resumeState"]["pack"]["scripted_answers"]
    assert hidden in json.dumps(saved["pack"]["hidden_rules"], ensure_ascii=False)
    assert hidden not in json.dumps(view, ensure_ascii=False)
    assert hidden not in json.dumps(dumped, ensure_ascii=False)


def test_public_session_view_hides_resume_action_holdout_outcomes():
    state = with_holdout(covered_state())
    state["resumeAction"] = {
        "action": "start",
        "holdout": [
            {
                "id": "H-2",
                "outcome": "rejected",
                "entity": "naru",
                "inputs": {"measurement": "SLA 안", "cause": "설정 오류"},
                "memo": "측정은 SLA 안이다. 담당자가 반려하기로 했다.",
            }
        ],
    }
    view = public_session_view(state)
    assert view["resumeAction"]["holdout"] == [
        {"id": "H-2", "entity": "naru", "inputs": {"measurement": "SLA 안", "cause": "설정 오류"}}
    ]
    assert "outcome" not in view["resumeAction"]["holdout"][0]
    assert "memo" not in view["resumeAction"]["holdout"][0]
    assert state["resumeAction"]["holdout"][0]["outcome"] == "rejected"
