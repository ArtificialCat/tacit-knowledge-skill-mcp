"""Generate one-factor probes from discovery data and rank unresolved questions."""
from __future__ import annotations

import json
import re
from collections import Counter
from itertools import combinations, islice, zip_longest

from .domain import DomainPack
from .hypotheses import active, choice, normalize
from .llm import ModelClient

_FIELDS = {
    "candidate_id": {"type": "string"},
    "scenario_id": {"type": "string"},
    "question": {"type": "string"},
    "document_condition": {"type": "string"},
    "source_actions": {"type": "array", "items": {"type": "string"}},
    "hypotheses": {"type": "array", "items": {"type": "string"}},
    "actions": {"type": "array", "items": {"type": "string"}},
}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "proposals": {"type": "array", "items": {
            "type": "object", "properties": _FIELDS,
            "required": [k for k in _FIELDS if k not in {"source_actions", "document_condition"}], "additionalProperties": False,
        }},
        "resolved_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["proposals", "resolved_ids"],
}
POLICY = """작성자에게 꼭 물을 가상 사건만 고른다. 질문 0개도 가능하다.
초안, 탐색 기록과 답변으로 해결됐거나 행동이 같은 후보는 resolved_ids에 둔다.
이미 패스한 판단을 다시 묻지 않는다. 근거가 부족하거나 비현실적인 조합은 제안하지 않는다.
사건 하나에 관찰 가능한 조건과 중립적인 질문 한 개만 쓴다. 정답, 과거 결과, 가설을 노출하지 않는다.
variants에서 scenario_id를 골라 inputs를 그대로 설명한다. 적합한 변형이 없으면 DOC를 써서
초안과 명시 규칙 안의 조건만으로 가상 상황을 묘사한다. 새 기준이나 숫자를 발명하지 않는다.
각 설명 가설을 hypotheses에, 각 가설이 예측하는 서로 다른 처리 행동을 같은 순서로 actions에 쓴다.
가설은 조건과 행동을 예측하는 설명이다. 선택지 자체를 가설로 만들지 않는다. 다른 설명이 같은 행동을 예측할 수 있다.
처음에는 서로 다른 조건의 후보를 여러 개 제안한다. 원본 기록이 있으면 source_actions에 가설별 원본 예측을
동일 순서로 행동 코드로 적는다. 과거 결과와 작성자 선택은 구분한다.
후속 질문은 같은 후보의 살아 있는 가설 이름을 그대로 모두 사용한다. 직전 상황의 조건 하나만 바꿔
예측이 갈릴 때만 제안한다. 문서 사례 후속 질문은 달라진 조건의 원문 구절을 document_condition에 넣는다.
판정에 필요한 정보 조회도 행동이다. 이미 확인한 정보와 충돌하는 제안은 제외한다. 단순한 표현 차이는 합친다. 가능하면 추가 정보 확인도 선택할 수 있게 한다. JSON만 반환한다."""


def selection_only(answer: str, scenario: dict) -> bool:
    """An action by itself is a case label, not a new general rule."""
    return choice(answer, scenario) is not None


def variants(pack: DomainPack, spec: dict) -> list[dict]:
    rows = [r for r in pack.evidence if r.get("inputs")]
    known = {json.dumps(r["inputs"], sort_keys=True) for r in rows}

    def vary(field):
        values = list(dict.fromkeys([*spec.get("variationValues", {}).get(field, []),
                                     *(r["inputs"][field] for r in rows)]))
        for row in rows:
            for value in values:
                inputs = {**row["inputs"], field: value}
                key = json.dumps(inputs, sort_keys=True)
                if key in known or type(value) is not type(row["inputs"][field]):
                    continue
                if inputs.get("expansionPromiseVerbalOnly") and not inputs.get("expansionPromised", True):
                    continue
                known.add(key)
                yield {"source": row[pack.id_field], "inputs": inputs, "changedField": field}

    # Round-robin prevents high-cardinality fields from exhausting the probe budget.
    streams = zip_longest(*(vary(field) for field in spec["variationFields"]))
    candidates = (v for batch in streams for v in batch if v is not None)
    return [{"id": f"S{i}", **v} for i, v in enumerate(islice(candidates, 64), 1)]


def select_probe(pack: DomainPack, model: ModelClient, state: dict, candidates: list[dict]) -> tuple:
    options = variants(pack, state["evaluationPlan"]["decisionSpec"])
    # A real discovery case can test the author's decision independently of the
    # recorded actor. Its old outcome is never included in the displayed turn.
    for row in pack.evidence:
        if row.get("inputs"):
            options.append({"id": "R-" + str(row[pack.id_field]), "source": row[pack.id_field],
                            "inputs": row["inputs"], "changedField": None})
    by_id = {s["id"]: s for s in options}
    pending = {c["id"]: c for c in candidates}
    previous = [{"question": t["question"], "answer": t["answer"], "scenario": t.get("scenario")}
                for t in state["turns"]]
    payload = {
        "task": "propose_scenarios", "draft": state["draftMarkdown"],
        "explicit_rules": pack.explicit_rules, "evidence": pack.public_evidence(),
        "candidates": candidates, "variants": options, "previous_answers": previous,
        "remaining_hypotheses": {cid: list(active(state, cid).values()) for cid in pending},
        "information_needs": state.get("informationNeeds", []),
        "decision_spec": state["evaluationPlan"]["decisionSpec"],
        "known_units": [u for u in state["units"] if u["status"] in ("approved", "ready_for_approval")],
    }
    reply = model.complete_json(POLICY, json.dumps(payload, ensure_ascii=False), SCHEMA)
    resolved = set(reply["resolved_ids"])
    used = {t["scenario"]["id"] for t in state["turns"] if t.get("scenario")}
    asked = {normalize(t["question"]) for t in previous}
    prior_inputs = [t["scenario"]["inputs"] for t in previous if t.get("scenario")]
    evidence = pack.evidence_by_id()
    ranked = []
    for item in reply["proposals"]:
        cid, sid = item["candidate_id"], item["scenario_id"]
        if cid not in pending or cid in resolved or (sid != "DOC" and sid not in by_id):
            continue
        question = item["question"].strip()
        if normalize(question) in asked:
            continue
        prior = [t["scenario"] for t in state["turns"] if t["candidateId"] == cid and t.get("scenario")]
        if sid == "DOC":
            documents = "\n".join([state["draftMarkdown"], *pack.explicit_rules])
            if set(re.findall(r"\d+(?:\.\d+)?", question)) - set(re.findall(r"\d+(?:\.\d+)?", documents)):
                continue
            condition = item.get("document_condition", "").strip()
            if prior and (not condition or condition not in documents or condition not in question
                          or any(condition in p["inputs"].get("situation", "") for p in prior)):
                continue
            scenario = {"id": f"DOC-{cid}-{len(prior)+1}", "inputs": {"situation": question}}
        else:
            scenario = by_id[sid]
        if prior:
            last, inputs = prior[-1]["inputs"], scenario["inputs"]
            if last.keys() != inputs.keys() or sum(last[k] != inputs[k] for k in last) != 1:
                continue
        if not question or scenario["id"] in used or scenario["inputs"] in prior_inputs:
            continue
        hypotheses = [normalize(h) for h in item["hypotheses"]]
        remaining = active(state, cid)
        if remaining and set(hypotheses) != set(remaining):
            continue
        actions = [a.strip() for a in item["actions"]]
        if len(actions) != len(hypotheses) or len(set(hypotheses)) != len(hypotheses):
            continue
        if not all(hypotheses) or any(normalize(a) in ("", "패스", "기타") for a in actions):
            continue
        counts = Counter(normalize(a) for a in actions)
        pairs = sum(a*b for a, b in combinations(counts.values(), 2))
        if not pairs:
            continue
        candidate = pending[cid]
        frequency = len({evidence[i][pack.entity_field] for i in candidate["evidenceIds"] if i in evidence})
        rank = (candidate["priority"] != "high", -pairs, -frequency, len(question), scenario["id"], cid)
        forecasts = [{"name": h, "action": a} for h, a in zip(item["hypotheses"], actions)]
        original = evidence.get(scenario.get("source"))
        original_actions = item.get("source_actions") or []
        if original and len(original_actions) == len(forecasts):
            for forecast, action in zip(forecasts, original_actions):
                if action in state["evaluationPlan"]["decisionSpec"]["actions"]:
                    forecast["sourceMatch"] = action == original.get(pack.outcome_field)
        probe = {**scenario, "sourceKind": "discovery" if sid.startswith("R-") else "synthetic", "purpose": "probe",
                 "decisionOptions": list({normalize(a): a for a in actions}.values()), "separatedPairs": pairs,
                 "selectionBasis": {"priority": candidate["priority"], "distinctEntities": frequency}}
        ranked.append((rank, candidate, question, probe, forecasts))
    best = min(ranked, key=lambda entry: entry[0]) if ranked else None
    return resolved, best
