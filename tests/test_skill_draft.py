import pytest

from tacit_harness.agent import handle
from tacit_harness.domain import pack_from_work
from tacit_harness.llm import ScriptedModel
from tacit_harness.store import save_state
from tacit_harness.skill_draft import draft_skill


def sample_state() -> dict:
    return {
        "domain": "claim-review",
        "units": [
            {
                "id": "KU-C1",
                "status": "approved",
                "claim": "전략 고객의 반복 장애는 제한된 보상을 검토한다.",
                "appliesWhen": ["같은 고객의 장애가 반복된다"],
                "doesNotApplyWhen": ["SLA 측정이 정상이다"],
                "signals": ["반복 횟수"],
                "action": "계약 한도 안의 크레딧을 검토한다.",
                "noviceMistake": "SLA 문구만 보고 전부 반려한다.",
                "procedureStep": "2",
            },
            {
                "id": "KU-C2",
                "status": "blocked",
                "claim": "충돌 중인 규칙",
                "appliesWhen": [],
                "doesNotApplyWhen": [],
                "signals": [],
                "action": "",
                "noviceMistake": "",
            },
        ],
        "conflicts": [{"id": "X-C2", "topic": "보상 한도"}],
        "signals": [
            {
                "type": "outcome_diversity",
                "outcomes": {"compensated": ["C-1"], "rejected": ["C-2"]},
            }
        ],
        "candidates": [
            {"id": "C1", "status": "confirmed", "evidenceIds": ["C-1", "C-2"]},
        ],
        "replay": {"passed": True, "matched": 1, "total": 1},
        "authorUsable": True,
    }


def test_draft_uses_only_approved_units():
    markdown = draft_skill(
        "claim-review",
        "클레임 보상 여부를 판단한다. 클레임, 보상, SLA 요청에 사용한다. /claim-review",
        sample_state(),
    )
    assert "전략 고객의 반복 장애는 제한된 보상을 검토한다." in markdown
    assert "충돌 중인 규칙" not in markdown
    assert "보상 한도" in markdown
    assert markdown.startswith("---\nname: claim-review\n")
    assert "적용 시점:" in markdown
    assert "행동: 계약 한도 안의 크레딧을 검토한다." in markdown
    assert "적용하지 않음:" in markdown
    assert "SLA 측정이 정상이다" in markdown
    assert "담당자 에스컬레이션:" in markdown
    assert "## 절차에 적용하는 판단 규칙" not in markdown


def test_draft_requires_approved_units():
    state = sample_state()
    state["units"][0]["status"] = "ready_for_approval"
    with pytest.raises(ValueError):
        draft_skill("claim-review", "클레임 판단", state)


def test_draft_action_works_for_saved_ad_hoc_session():
    state = sample_state()
    state["sessionId"] = "adhoc-1"
    state["pack"] = {
        "id": "claim-review",
        "title": "클레임 보상 심사",
        "explicit_rules": [],
        "experts": [{"name": "작성자", "role": "primary"}],
        "evidence": [{"id": "C-1", "outcome": "rejected", "entity": "naru", "memo": "설정 오류"}],
        "id_field": "id",
        "outcome_field": "outcome",
        "entity_field": "entity",
        "memo_field": "memo",
        "reason_field": None,
        "hidden_rules": [],
        "scripted_answers": {},
    }
    save_state("adhoc-1", state)
    result = handle(
        {
            "action": "draft_skill",
            "session_id": "adhoc-1",
            "skill_name": "claim-review",
            "description": "클레임 보상 여부를 판단한다. /claim-review",
        },
        ScriptedModel(lambda *_args: {}),
    )
    assert "전략 고객의 반복 장애" in result["skillDraft"]


def test_draft_keeps_procedure_and_binds_approved_rules():
    state = sample_state()
    state["draftMarkdown"] = """---
name: claim-review
description: 이전 설명
---

# 클레임 보상 심사

## 절차

1. 장애 기록을 확인한다.
2. 보상 여부를 판단한다.

## 애매하면

초안만으로 결정하기 어려운 경우는 비워 둔다.
"""
    markdown = draft_skill(
        "claim-review",
        "클레임 보상 여부를 판단한다. /claim-review",
        state,
    )
    assert "클레임 보상 여부를 판단한다. /claim-review" in markdown
    assert "이전 설명" not in markdown
    procedure_at = markdown.find("## 절차")
    step_at = markdown.find("2. 보상 여부를 판단한다.")
    rule_at = markdown.find("단계 2 / KU-C1")
    ambiguous_at = markdown.find("## 애매하면")
    assert procedure_at < step_at < rule_at < ambiguous_at
    assert "적용 시점:" in markdown
    assert "- 같은 고객의 장애가 반복된다" in markdown
    assert "행동: 계약 한도 안의 크레딧을 검토한다." in markdown
    assert "적용하지 않음:" in markdown
    assert "담당자 에스컬레이션:" in markdown
    assert "## 절차에 적용하는 판단 규칙" not in markdown


def test_unmatched_procedure_step_is_marked_for_author_confirmation():
    state = sample_state()
    state["units"][0]["procedureStep"] = "9"
    state["draftMarkdown"] = """---
name: claim-review
description: 이전 설명
---

# 클레임 보상 심사

## 절차

1. 장애 기록을 확인한다.
2. 보상 여부를 판단한다.

## 애매하면

초안만으로 결정하기 어려운 경우는 비워 둔다.
"""
    markdown = draft_skill(
        "claim-review",
        "클레임 보상 여부를 판단한다. /claim-review",
        state,
    )
    last_step_at = markdown.find("2. 보상 여부를 판단한다.")
    confirm_at = markdown.find("## 작성자 확인이 필요한 연결")
    rule_at = markdown.find("KU-C1")
    assert last_step_at < confirm_at < rule_at
    assert "단계 2 / KU-C1" not in markdown
    assert "절차 단계가 없거나 맞지 않아 작성자 확인이 필요하다." in markdown

    state["units"][0]["procedureStep"] = ""
    missing = draft_skill(
        "claim-review",
        "클레임 보상 여부를 판단한다. /claim-review",
        state,
    )
    assert "단계 2 / KU-C1" not in missing
    assert "## 작성자 확인이 필요한 연결" in missing


def test_escalation_keeps_original_handoff_wording():
    state = sample_state()
    state["units"][0]["doesNotApplyWhen"] = ["담당 트레이더가 아니면 원래 담당자에게 넘긴다"]
    state["draftMarkdown"] = """---
name: claim-review
description: 이전 설명
---

# 클레임 보상 심사

## 절차

1. 장애 기록을 확인한다.
2. 보상 여부를 판단한다.
"""
    markdown = draft_skill(
        "claim-review",
        "클레임 보상 여부를 판단한다. /claim-review",
        state,
    )
    assert "담당 트레이더가 아니면 원래 담당자에게 넘긴다" in markdown
    assert "규칙이 맞지 않거나 예외이면 담당자에게 확인한다." not in markdown


def test_work_records_become_a_pack():
    pack = pack_from_work(
        "claim-review",
        "클레임 보상 심사",
        [{"id": "C-1", "outcome": "rejected", "entity": "naru", "memo": "설정 오류", "reason": "SLA"}],
    )
    assert pack.reason_field == "reason"
    assert pack.evidence[0]["entity"] == "naru"
