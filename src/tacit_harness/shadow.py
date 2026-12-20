"""One read-only poll of an opt-in operational snapshot. Single writer per session."""
from __future__ import annotations

from datetime import datetime, timezone

from .cases import _spec, allowed_inputs
from .evaluation import version_documents, version_predictions, version_report
from .llm import BedrockModel
from .sources import manifest, read_rows, timestamp
from .store import load_state, save_state
from .sufficiency import evaluate_sufficiency


def _now():
    return datetime.now(timezone.utc)


def observe_shadow(session_id: str, model=None) -> dict:
    state = load_state(session_id) or {}
    plan = state.get("evaluationPlan") or {}
    if state.get("pendingJudgment"):
        raise ValueError("진행 중인 판단을 먼저 완료하세요.")
    if not plan.get("sourceRef") or not evaluate_sufficiency(state)["passed"]:
        raise ValueError("등록 자료를 사용하고 검증과 사용 확인을 마친 세션이 필요합니다.")
    docs = version_documents(state)
    spec = plan["decisionSpec"]
    config = manifest(plan["sourceRef"])
    if not config.get("shadowEvents") or _spec(config.get("decisionSpec", {})) != spec:
        raise ValueError("해당 평가 기준으로 등록된 운영 자료가 없습니다.")
    if docs["V2"] != state["verifiedSkillDocument"]:
        raise ValueError("검증된 문서가 변경됐습니다.")
    model = model or BedrockModel()
    runner = getattr(model, "model_id", model.name)
    if model.name == "host" or state["comparison"]["runner"] != runner:
        raise ValueError("검증에 사용했던 독립 실행기가 필요합니다.")
    identity = {"documents": docs, "runner": runner, "planId": plan["planId"]}
    ledger = load_state(session_id, collection="shadow") or {"identity": identity, "events": {}}
    if identity != ledger["identity"]:
        raise ValueError("운영 비교 중 문서나 평가 기준이 변경됐습니다.")
    events = ledger["events"]
    seen, pending = set(), []
    now = _now()
    for row in read_rows(config["shadowEvents"]):
        key = str(row.get("id") or "").strip()
        if not key or key in seen or row.get("policyVersion") != spec["policyVersion"]:
            raise ValueError("사건 ID 중복·누락 또는 정책 버전 불일치입니다.")
        seen.add(key)
        inputs = allowed_inputs(row.get("inputs"), spec)
        available = timestamp(row.get("availableAt"))
        if not inputs or available > now:
            raise ValueError("판정 전 입력이나 시각이 유효하지 않습니다.")
        item = events.setdefault(key, {"inputs": inputs, "availableAt": row["availableAt"]})
        if inputs != item["inputs"] or item["availableAt"] != row["availableAt"]:
            raise ValueError("운영 사건의 원본 입력이 변경됐습니다.")
        if row.get("outcome") is None and row.get("decidedAt") is None:
            if "decidedAt" in item:
                raise ValueError("운영 사건의 결과가 사라졌습니다.")
            if "predictions" not in item:
                pending.append(item)
            continue
        action = row.get("outcome")
        decided = timestamp(row.get("decidedAt"))
        if action not in spec["actions"] or not available < decided <= now:
            raise ValueError("운영 사건의 결과 또는 결정 시각이 유효하지 않습니다.")
        if item.get("decidedAt", row["decidedAt"]) != row["decidedAt"] or item.get("expected", action) != action:
            raise ValueError("이미 관측한 결정이 변경됐습니다.")
        item.update(expected=action, decidedAt=row["decidedAt"],
                    late="predictedAt" not in item or timestamp(item["predictedAt"]) >= decided)

    if pending:
        predictions = version_predictions(model, docs, spec, pending)
        finished = _now().isoformat()
        for i, item in enumerate(pending):
            item.update(predictions={v: values[i] for v, values in predictions.items()}, predictedAt=finished)
    save_state(session_id, ledger, collection="shadow")
    scored = [e for e in events.values() if e.get("late") is False]
    results = {v: [e["predictions"][v] for e in scored] for v in docs}
    return {"mode": "shadow", "newPredictions": len(pending),
            "pending": sum("expected" not in e for e in events.values()),
            "late": sum(bool(e.get("late")) for e in events.values()),
            "comparison": version_report(scored, results, spec, docs)}
