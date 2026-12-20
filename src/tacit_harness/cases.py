"""Freeze the draft and split local evidence before exposing discovery data."""
from __future__ import annotations

import json
import re
import uuid
from collections import Counter, defaultdict
from typing import Any

from .domain import DOMAINS, DomainPack, list_packs, load_pack, pack_to_dict
from .sources import snapshot
from .store import load_state, save_state

# Domain packs declare allowed pre-decision fields. User records must additionally
# provide them under inputs. Never promote raw notes or post-decision fields.
FORBIDDEN = {
    "id", "entity", "customerid", "customername", "memo", "outcome", "decision",
    "expected", "expecteddecision", "actualdecision", "decidedat", "parentid", "groupid", "approvalcomment", "lossreason", "statedreason",
    "finaldiscountpct", "termyears", "prepaid", "nextyearbasepricerecovered", "discountopened",
}


def get_plan(plan_id: str) -> dict:
    plan = load_state(plan_id, collection="plans")
    if not plan or plan["summary"]["planId"] != plan_id:
        raise ValueError("평가 계획을 찾을 수 없습니다.")
    return plan


def _spec(raw: dict) -> dict:
    spec = {"decisionPoint": "work.decision"}
    for name in ("inputFields", "variationFields", "actions", "approvalActions"):
        items = raw.get(name, [])
        if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
            raise ValueError(f"{name}에 문자열 배열이 필요합니다.")
        spec[name] = list(dict.fromkeys(items))
    if "insufficient_information" in spec["actions"]:
        raise ValueError("insufficient_information은 판단 유보 전용 코드입니다.")
    if any(re.sub(r"[\W_]", "", f).lower() in FORBIDDEN for f in spec["inputFields"]):
        raise ValueError("판정 후 정보나 식별자를 입력에 포함할 수 없습니다.")
    if not set(spec["variationFields"]) <= set(spec["inputFields"]):
        raise ValueError("변형할 필드는 입력 필드여야 합니다.")
    if not set(spec["approvalActions"]) <= set(spec["actions"]):
        raise ValueError("승인 행동이 비교할 행동 목록에 없습니다.")
    for name in ("decisionPoint", "timeField", "cutoff", "minPerAction", "policyVersion"):
        if name in raw:
            spec[name] = raw[name]
    if ("timeField" in spec) != ("cutoff" in spec):
        raise ValueError("timeField와 cutoff를 함께 지정하세요.")
    for key in ("timeField", "decisionPoint", "policyVersion"):
        if key in spec and (not isinstance(spec[key], str) or not spec[key].strip()):
            raise ValueError(f"{key}에는 비어 있지 않은 문자열을 넣어야 합니다.")
    if "cutoff" in spec and type(spec["cutoff"]) not in (int, float, str):
        raise ValueError("cutoff는 연도나 시간 문자열이어야 합니다.")
    if "minPerAction" in spec and (type(spec["minPerAction"]) is not int or spec["minPerAction"] < 1):
        raise ValueError("minPerAction은 양의 정수여야 합니다.")
    for field in ("coverageSlices", "variationValues"):
        data = raw.get(field, {})
        if not isinstance(data, dict):
            raise ValueError(f"{field}에는 객체가 필요합니다.")
        for key, values in data.items():
            if field == "coverageSlices":
                if not isinstance(values, dict) or not values or not values.keys() <= set(spec["inputFields"]):
                    raise ValueError("coverageSlices에는 입력 필드의 조건이 필요합니다.")
                values = list(values.values())
            elif key not in spec["variationFields"] or not isinstance(values, list):
                raise ValueError("variationValues는 변형 허용 필드의 값 목록이어야 합니다.")
            if any(type(v) not in (bool, str, int, float) for v in values):
                raise ValueError("비교 조건은 단순 값이어야 합니다.")
        if data:
            spec[field] = data
    return spec


def _groups(rows: list[dict], pack: DomainPack) -> list[list[dict]]:
    # Connected components keep related customers, incidents and variants together.
    parent = {}

    def root(key):
        parent.setdefault(key, key)
        while key != parent[key]:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    seen = set()
    for row in rows:
        if any(row.get(k) in (None, "") for k in (pack.id_field, pack.entity_field)):
            raise ValueError("사건 ID와 대상 ID가 필요합니다.")
        rid = str(row[pack.id_field])
        if rid in seen:
            raise ValueError("중복된 사건 ID입니다.")
        seen.add(rid)
        for field, prefix in ((pack.entity_field, "entity"), ("groupId", "group"), ("parentId", "id")):
            if row.get(field) not in (None, ""):
                parent[root((prefix, str(row[field])))] = root(("id", rid))
    groups = defaultdict(list)
    for row in rows:
        groups[root(("id", str(row[pack.id_field])))].append(row)
    return list(groups.values())


def _split(rows: list[dict], pack: DomainPack, spec: dict) -> tuple[list, list, Counter]:
    groups = _groups(rows, pack)
    excluded = Counter()
    if "cutoff" in spec:
        discovery, evaluation = [], []
        field, cutoff = spec["timeField"], spec["cutoff"]
        for group in groups:
            if any(r.get(field) is None for r in group):
                excluded["unknownTime"] += len(group)
            elif any(type(r[field]) is not type(cutoff) for r in group):
                raise ValueError("판정 시각 필드와 cutoff는 같은 형식이어야 합니다.")
            elif all(r[field] >= cutoff for r in group):
                evaluation.extend(group)
            else:
                discovery.extend(r for r in group if r[field] < cutoff)
                excluded["returningEntity"] += sum(r[field] >= cutoff for r in group)
        return discovery, evaluation, excluded

    # No temporal evidence: reserve whole groups in stable source order. Keep at
    # least two for discovery when possible (the small claims pack has three).
    eligible = [g for g in groups if any(r.get("inputs") and r.get(pack.outcome_field) in spec["actions"] for r in g)]
    count = min(max(2, len(groups) // 4), max(0, len(groups) - 2), len(eligible))
    held = {str(r[pack.id_field]) for group in eligible[len(eligible) - count:] for r in group}
    return ([r for r in rows if str(r[pack.id_field]) not in held],
            [r for r in rows if str(r[pack.id_field]) in held], excluded)


def allowed_inputs(raw: dict, spec: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("inputs는 판정 전 필드의 객체여야 합니다.")
    inputs = {key: raw.get(key) for key in spec["inputFields"]}
    if any(type(v) not in (str, bool, int, float) or not str(v).strip() for v in inputs.values()):
        return {}
    return inputs


def prepare_evaluation(draft: str, domain: str = "", records: list | None = None,
                       decision_spec: dict | None = None, source_ref: str = "") -> dict[str, Any]:
    if not draft.strip():
        raise ValueError("평가 기준이 될 초안이 필요합니다.")
    if records is not None and (not isinstance(records, list) or not all(isinstance(r, dict) for r in records)):
        raise ValueError("records_json에는 업무 기록 배열을 넣으세요.")
    if decision_spec is not None and not isinstance(decision_spec, dict):
        raise ValueError("decision_spec_json에는 판단 정의 객체를 넣으세요.")
    if source_ref:
        if domain or records or decision_spec:
            raise ValueError("등록 자료와 별도 평가 자료를 섞을 수 없습니다.")
        documents, records, decision_spec = snapshot(source_ref)
        if documents:
            draft = draft.rstrip() + "\n\n## 적용 정책 문서\n\n" + documents + "\n"
    if domain:
        if domain not in list_packs() or records or decision_spec:
            raise ValueError("내장 도메인은 자체 자료와 판단 정의를 사용합니다.")
        spec_path = DOMAINS / domain / "decision.json"
        if not spec_path.is_file():
            raise ValueError("도메인에 decision.json 판단 정의가 없습니다.")
        pack = load_pack(domain)
        spec = _spec(json.loads(spec_path.read_text(encoding="utf-8")))
        kind = "fixture"
    else:
        spec = _spec(decision_spec or {})
        pack = DomainPack("work", "업무 판단", [], [{"name": "작성자", "role": "primary"}],
                          records or [], "id", "outcome", "entity", "memo", None, [], {})
        kind = "provided" if records else "documents"
    rows = []
    for original in pack.evidence:
        raw = original if domain else original.get("inputs") or {}
        rows.append({**original, "inputs": allowed_inputs(raw, spec)})
    discovery, reserved, excluded = _split(rows, pack, spec)
    cases = []
    for row in reserved:
        action = row.get(pack.outcome_field)
        if action not in spec["actions"]:
            excluded["unmappedOutcome"] += 1
        elif not row["inputs"]:
            excluded["missingInputs"] += 1
        else:
            cases.append({"inputs": row["inputs"], "expected": action, "sourceId": row[pack.id_field]})

    entities = {}
    pack.evidence = []
    for row in discovery:
        entity = entities.setdefault(str(row[pack.entity_field]), f"E{len(entities) + 1}")
        pack.evidence.append({
            pack.id_field: str(row[pack.id_field]), pack.entity_field: entity,
            pack.outcome_field: row.get(pack.outcome_field), pack.memo_field: row.get(pack.memo_field, ""),
            "inputs": row["inputs"],
        })
    pack.hidden_rules, pack.scripted_answers = [], {}
    plan_id = str(uuid.uuid4())
    summary = {
        "planId": plan_id, "sourceKind": kind, "decisionSpec": spec,
        "sourceCount": len(rows), "discoveryCount": len(discovery),
        "evaluationCount": len(cases), "excluded": dict(+excluded),
        "inputProfile": input_profile(cases, spec),
    }
    if source_ref:
        summary["sourceRef"] = source_ref
    save_state(plan_id, {"summary": summary, "draft": draft, "pack": pack_to_dict(pack),
                         "cases": cases}, collection="plans")
    return summary


def input_key(inputs: dict) -> str:
    """Compare every permitted input, independently of JSON key order."""
    return json.dumps(inputs, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def input_profile(rows: list[dict], spec: dict) -> dict:
    """Label-free diagnostics, safe to show before either prediction."""
    count = len(rows)
    frequencies = Counter(input_key(row["inputs"]) for row in rows)
    largest = max(frequencies.values(), default=0)
    slices = {}
    for name, conditions in spec.get("coverageSlices", {}).items():
        matches = [r for r in rows if all(r["inputs"].get(k) == v for k, v in conditions.items())]
        slices[name] = {"total": len(matches), "distinct": len({input_key(r["inputs"]) for r in matches})}
    missing = [name for name, stats in slices.items() if not stats["total"]]
    return {
        "total": count, "distinct": len(frequencies), "duplicates": count - len(frequencies),
        "duplicateShare": (count - len(frequencies)) / count if count else None,
        "largestGroup": largest, "largestShare": largest / count if count else None,
        "dominantGroup": largest > count / 2, "slices": slices, "uncoveredSlices": missing,
    }
