from __future__ import annotations

from collections import defaultdict
from typing import Any

from .domain import DomainPack


def observe_signals(pack: DomainPack) -> list[dict[str, Any]]:
    """Turn raw evidence into domain-agnostic contrast signals.

    The model decides which signals are worth interviewing. This function only
    reports observable differences. It does not know hidden evaluation rules.
    """
    signals: list[dict[str, Any]] = []
    by_outcome: dict[str, list[str]] = defaultdict(list)
    by_entity: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in pack.evidence:
        evidence_id = str(item[pack.id_field])
        by_outcome[str(item.get(pack.outcome_field))].append(evidence_id)
        by_entity[str(item.get(pack.entity_field))].append(item)

    if len(by_outcome) >= 2:
        signals.append(
            {
                "type": "outcome_diversity",
                "summary": "같은 업무 기록에서 결과가 여러 갈래로 나뉜다.",
                "outcomes": {key: value[:8] for key, value in by_outcome.items()},
            }
        )

    repeated = []
    for entity, rows in by_entity.items():
        if len(rows) >= 2:
            repeated.append(
                {
                    "entity": entity,
                    "evidence_ids": [str(row[pack.id_field]) for row in rows],
                    "outcomes": [str(row.get(pack.outcome_field)) for row in rows],
                }
            )
    if repeated:
        signals.append(
            {
                "type": "repeated_entity",
                "summary": "같은 대상에서 판단이 반복된다.",
                "entities": repeated[:12],
            }
        )

    if pack.reason_field:
        mismatches = []
        for item in pack.evidence:
            reason = str(item.get(pack.reason_field) or "")
            memo = str(item.get(pack.memo_field) or "")
            if reason and memo and reason not in memo:
                mismatches.append(str(item[pack.id_field]))
        if mismatches:
            signals.append(
                {
                    "type": "reason_memo_gap",
                    "summary": "기록된 사유와 메모의 내용이 서로 다르다.",
                    "evidence_ids": mismatches[:12],
                }
            )

    return signals
