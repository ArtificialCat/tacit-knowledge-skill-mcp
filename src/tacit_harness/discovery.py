"""Find information gaps from discovery-only data and explicit author lookups."""
from __future__ import annotations

import re
from collections import defaultdict

from .cases import input_key


def discovery_context(pack, draft: str, spec: dict) -> dict:
    grouped = defaultdict(list)
    fields = spec["inputFields"]
    absent = set()
    for row in pack.evidence:
        if row.get("inputs"):
            grouped[input_key(row["inputs"])].append(row)
        else:
            absent.add(row[pack.id_field])
    conflicts = [[r[pack.id_field] for r in group] for group in grouped.values()
                 if len({r.get(pack.outcome_field) for r in group if r.get(pack.outcome_field)}) > 1]
    return {
        "unmentionedFieldNames": [f for f in fields if f.casefold() not in draft.casefold()],
        "recordsWithoutCompleteInputs": sorted(absent),
        "sameInputsDifferentDecisions": conflicts,
        "policy": "필드명과 업무 용어의 동의어를 먼저 확인한다. 같은 입력의 결정이 다르면 메모와 절차에서 "
                  "판정 전 조회할 정보·출처를 찾는다. 자료에 등장하는 누락 변수와 조회 절차는 information_needs에 "
                  "field, source, when, evidence_ids로 제안한다. 문서에만 있으면 원문을 source에 인용한다. "
                  "판정 전 확인할 수 없는 값은 쓰지 않는다. 제안은 가설로만 둔다.",
    }


def proposed_lookups(review: dict, pack, draft: str) -> list[dict]:
    proposals = []
    for need in review.get("information_needs") or []:
        ids = need["evidence_ids"]
        source = need["source"].strip()
        if not source or not need["field"].strip() or not need["when"].strip():
            continue
        if not set(ids) <= pack.evidence_by_id().keys() or (not ids and source not in draft):
            continue
        proposals.append({**need, "status": "hypothesis"})
    return proposals


def record_lookup(state: dict, turn: dict) -> None:
    answer = turn["answer"].strip()
    if turn.get("selectedAction") == "추가 정보 확인" or re.search(
        r"(?:확인|조회|찾아보|살펴보|확보|check\b|look up\b)", answer, re.I
    ):
        state.setdefault("informationNeeds", []).append({
            "turnId": turn["id"], "candidateId": turn["candidateId"], "answer": answer,
            "status": "unspecified" if turn.get("caseOnly") else "review_required",
        })


def rule_evidence(state: dict) -> list[dict]:
    result = []
    for unit in state.get("units", []):
        related = [t for t in state.get("turns", []) if t["candidateId"] == unit["candidateId"]]
        result.append({
            "unitId": unit["id"], "origin": "records" if unit.get("inferred") else "interview",
            "status": unit["status"], "procedureStep": unit.get("procedureStep", ""),
            "sources": unit.get("sources", []), "turnIds": [t["id"] for t in related],
            "validation": "unmeasured",
            **(state.get("comparison") or {}).get("ruleMetrics", {}).get(unit["id"], {}),
        })
    return result
