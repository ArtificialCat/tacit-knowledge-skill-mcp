from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DOMAINS = ROOT / "domains"


@dataclass
class DomainPack:
    id: str
    title: str
    explicit_rules: list[str]
    experts: list[dict[str, str]]
    evidence: list[dict[str, Any]]
    id_field: str
    outcome_field: str
    entity_field: str
    memo_field: str
    reason_field: str | None
    hidden_rules: list[dict[str, Any]]
    scripted_answers: dict[str, str]

    def evidence_by_id(self) -> dict[str, dict[str, Any]]:
        return {str(item[self.id_field]): item for item in self.evidence}

    def public_evidence(self) -> list[dict[str, Any]]:
        """Evidence the model may see. Hidden evaluation rules stay out."""
        return self.evidence


def pack_from_work(
    skill_name: str,
    work_title: str,
    evidence: list[dict[str, Any]],
    explicit_rules: list[str] | None = None,
    expert_name: str = "작성자",
) -> DomainPack:
    if not evidence:
        raise ValueError("업무 기록이 필요합니다.")
    sample = evidence[0]
    for field in ("id", "outcome", "entity", "memo"):
        if field not in sample:
            raise ValueError(f"업무 기록에 {field} 필드가 필요합니다.")
    return DomainPack(
        id=skill_name,
        title=work_title,
        explicit_rules=explicit_rules or [],
        experts=[{"name": expert_name, "role": "primary"}],
        evidence=evidence,
        id_field="id",
        outcome_field="outcome",
        entity_field="entity",
        memo_field="memo",
        reason_field="reason" if "reason" in sample else None,
        hidden_rules=[],
        scripted_answers={},
    )


def pack_to_dict(pack: DomainPack) -> dict[str, Any]:
    return {
        "id": pack.id,
        "title": pack.title,
        "explicit_rules": pack.explicit_rules,
        "experts": pack.experts,
        "evidence": pack.evidence,
        "id_field": pack.id_field,
        "outcome_field": pack.outcome_field,
        "entity_field": pack.entity_field,
        "memo_field": pack.memo_field,
        "reason_field": pack.reason_field,
        "hidden_rules": pack.hidden_rules,
        "scripted_answers": pack.scripted_answers,
    }


def pack_from_dict(data: dict[str, Any]) -> DomainPack:
    return DomainPack(**data)


def load_pack(domain_id: str) -> DomainPack:
    pack_dir = DOMAINS / domain_id
    meta = json.loads((pack_dir / "pack.json").read_text(encoding="utf-8"))
    evidence = json.loads((ROOT / meta["evidence_path"]).read_text(encoding="utf-8"))
    hidden_path = meta.get("hidden_rules_path")
    hidden = []
    if hidden_path:
        hidden = json.loads((ROOT / hidden_path).read_text(encoding="utf-8"))
    answers_path = pack_dir / "scripted_answers.json"
    answers = {}
    if answers_path.exists():
        answers = json.loads(answers_path.read_text(encoding="utf-8"))
    return DomainPack(
        id=meta["id"],
        title=meta["title"],
        explicit_rules=meta["explicit_rules"],
        experts=meta["experts"],
        evidence=evidence,
        id_field=meta["id_field"],
        outcome_field=meta["outcome_field"],
        entity_field=meta["entity_field"],
        memo_field=meta["memo_field"],
        reason_field=meta.get("reason_field"),
        hidden_rules=hidden,
        scripted_answers=answers,
    )


def list_packs() -> list[str]:
    return sorted(path.name for path in DOMAINS.iterdir() if (path / "pack.json").exists())
