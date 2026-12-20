import json

from tacit_harness.domain import load_pack
from tacit_harness.llm import ScriptedModel
from tacit_harness.loop import run_simulation
from tacit_harness.signals import observe_signals


def responder(system: str, user: str, schema: dict):
    payload = json.loads(user)
    task = payload["task"]
    if task == "propose_candidates":
        evidence = payload["evidence"]
        first = evidence[0]
        second = evidence[1] if len(evidence) > 1 else evidence[0]
        id_key = "id"
        return {
            "candidates": [
                {
                    "id": "K1",
                    "title": "결과 차이의 판단 기준",
                    "why": "결과가 갈린 기록의 판단 기준을 확인한다.",
                    "evidence_ids": [first[id_key], second[id_key]],
                    "priority": "high",
                    "needs_cross_check": True,
                }
            ]
        }
    if task == "ask_question":
        return {
            "question": "이 두 기록의 결과가 다른 이유를 관찰 가능한 신호로 말해 주십시오.",
            "evidence_ids": payload["candidate"]["evidenceIds"],
        }
    if task == "compile_unit":
        answers = " ".join(turn["answer"] or "" for turn in payload["turns"])
        return {
            "claim": answers[:180],
            "applies_when": ["관련 증거가 있을 때"],
            "does_not_apply_when": ["증거가 반대일 때"],
            "signals": ["반복", "조건"],
            "action": "조건을 확인한 뒤 처리한다.",
            "novice_mistake": "표면 사유만 본다.",
        }
    if task == "check_unit":
        claim = payload["unit"]["claim"]
        ready = "보면" not in claim and len(claim) > 20
        return {
            "ready": ready,
            "gaps": [] if ready else ["관찰 가능한 조건이 부족하다"],
            "follow_up": "조건을 더 구체화해 주십시오.",
            "faithful": True,
            "contradictions": [],
        }
    if task == "judge_conflict":
        answers = [turn["answer"] for turn in payload["turns"]]
        conflict = len(set(answers)) > 1
        return {"conflict": conflict, "reason": "전문가 답변이 서로 다르다." if conflict else "합의"}
    raise AssertionError(task)


def test_signals_do_not_need_hidden_rules():
    pack = load_pack("renewal_quotes")
    signals = observe_signals(pack)
    blob = json.dumps(signals, ensure_ascii=False)
    for rule in pack.hidden_rules:
        assert rule["statement"] not in blob
    assert {item["type"] for item in signals} >= {"outcome_diversity", "repeated_entity"}


def test_same_loop_runs_two_domain_packs_and_hides_rules_from_model():
    for domain_id in ("renewal_quotes", "claim_review"):
        model = ScriptedModel(responder)
        state = run_simulation(domain_id, model)
        assert state["candidates"]
        assert state["units"]
        joined = "\n".join(call["user"] + call["system"] for call in model.calls)
        pack = load_pack(domain_id)
        for rule in pack.hidden_rules:
            assert rule["statement"] not in joined
        assert state["model"] == "scripted-test-double"
        assert state["modelAssisted"] is False


def test_conflict_blocks_publication():
    model = ScriptedModel(responder)
    state = run_simulation("renewal_quotes", model)
    assert state["conflicts"]
    assert all(unit["status"] != "approved" for unit in state["units"])
