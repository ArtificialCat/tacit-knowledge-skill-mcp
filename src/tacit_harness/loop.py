from __future__ import annotations

import json
from typing import Any

from .discovery import discovery_context, proposed_lookups, record_lookup
from .domain import DomainPack, load_pack
from .evaluation import discovery_predictions
from .hypotheses import active, choice, observe, register
from .llm import ModelClient
from .scenarios import select_probe
from .schemas import (
    CANDIDATES_SCHEMA,
    CHECK_SCHEMA,
    CONFLICT_SCHEMA,
    DRAFT_QUESTION_SCHEMA,
    DRAFT_REVIEW_SCHEMA,
    QUESTION_SCHEMA,
    UNIT_SCHEMA,
)
from .signals import observe_signals
from .skill_draft import procedure_step_refs
from .sufficiency import check_coverage, decision_points, invalidate_replay

SYSTEM = """너는 기업 암묵지 추출 하네스의 판단 역할이다.
문서에 적힌 규칙만 반복하지 말고, 증거와 전문가 답변에서 관찰 가능한 조건, 신호, 행동을 끌어내라.
'보면 안다'처럼 다른 사람이 확인할 수 없는 말은 지식으로 인정하지 마라.
숨겨진 평가 규칙을 추측해 채워 넣지 말고, 주어진 증거와 답변만 사용하라.
작성자 답과 다른 규칙을 만들지 마라. 답이 '작성자에게 확인'이면 그 확인을 규칙에 남겨라.
질문에는 가능한 경우 결과가 갈린 기록 두 건을 붙이고, 차이를 관찰 가능한 신호로 바꾸게 하라.
같은 질문을 다시 하지 마라. 일반 질문은 후보당 한 번이며 사례 대조는 조건 하나를 바꿔 남은 가설을 구분할 때만 한다.
조건과 행동이 이미 있으면 주니어 실수나 반례를 더 묻지 마라.
초안이 있으면 초안에 이미 있는 규칙은 다시 묻지 마라.
초안과 기록만으로 추론할 수 있는 결정 과정과 규칙은 inferred_units로 남겨라.
초안 절차가 있으면 규칙이 붙는 단계 번호나 문구를 procedure_step에 남겨라.
review_draft에서 초안이 결과를 전부 설명하는 기록만 covered_evidence_ids에 넣어라.
같은 상황에서 답에 따라 실제 행동이 달라지고 작성자만 결정할 수 있는 기준만 gaps에 남겨라.
같은 기준으로 해결되는 사례는 하나로 합치고 여러 결정을 좌우하는 기준을 우선하라. gaps는 비어도 된다.
설명 보강, 문체나 예시 선호, 메모 길이, 결과의 다양성 자체는 질문 사유가 아니다.
기록에 없는 규칙을 추론으로 지어내지 마라.
JSON만 반환하라."""

DRAFT_QUESTION_POLICY = """
먼저 초안, 명시 규칙, 기록, 기존 지식 단위, 다른 후보에 대한 답까지 대조하라.
이미 해결된 기준, 보류한 질문의 재표현, 행동이 달라지지 않는 차이는 묻지 마라.
생략하면 question은 빈 문자열, decision_options와 evidence_ids는 빈 배열로 두고 reason에 근거를 써라.
질문이 꼭 필요하면 decision_options에 같은 상황에서 답에 따라 갈리는 서로 다른 행동을 두 개 이상,
reason에 기존 근거로 선택할 수 없는 이유를 써라. 가능한 경우 짧은 선택지와 함께 기준 하나만 물어라.
선택지를 채우려고 새 정책이나 임계값을 만들지 마라."""

MAX_QUESTIONS_PER_CANDIDATE = 1
MAX_INTERVIEW_QUESTIONS = 3
OPTIONAL_GAP_HINTS = ("주니어", "실수", "반례")
STOP_ANSWERS = {"그만", "충분해", "여기까지", "인터뷰그만", "이제그만", "그만하자"}
SKIP_ANSWERS = {"몰라", "모름", "모르겠다", "잘모르겠다", "나도잘모르겠다", "패스", "넘어가", "넘어가자"}

INTERVIEW_POLICY = [
    "추론으로 닫히지 않은 빈칸만 한 번 묻는다.",
    "이미 한 질문과 같은 내용을 다시 묻지 않는다.",
    "인터뷰는 0개도 가능하다. 세션 전체에서 최대 세 개다.",
    "첫 답에 조건과 행동이 있으면 그 후보를 닫는다.",
    "모르겠다거나 패스하면 해당 기준만 보류하고, 그만이라고 하면 인터뷰를 멈춘다.",
]


def _evidence_slice(pack: DomainPack, evidence_ids: list[str]) -> list[dict[str, Any]]:
    lookup = pack.evidence_by_id()
    return [lookup[item] for item in evidence_ids if item in lookup]


def _known_evidence_ids(pack: DomainPack, evidence_ids: list[str]) -> list[str]:
    lookup = pack.evidence_by_id()
    return [item for item in evidence_ids if item in lookup]


def contrast_evidence_ids(pack: DomainPack, candidate: dict[str, Any]) -> list[str]:
    ids = _known_evidence_ids(pack, list(candidate.get("evidenceIds") or []))
    if len(ids) >= 2:
        return ids[:6]

    wanted = set(ids)
    extras: list[str] = []
    for item in pack.evidence:
        evidence_id = str(item[pack.id_field])
        if evidence_id in wanted:
            continue
        extras.append(evidence_id)
        if len(ids) + len(extras) >= 2:
            break
    return (ids + extras)[:6]


def normalize_question_evidence(
    pack: DomainPack,
    candidate: dict[str, Any],
    asked_ids: list[str],
    covered_ids: set[str] | None = None,
) -> list[str]:
    covered = covered_ids or set()
    pool = [
        evidence_id
        for evidence_id in contrast_evidence_ids(pack, candidate)
        if evidence_id not in covered or evidence_id in (candidate.get("evidenceIds") or [])
    ]
    chosen = [
        evidence_id
        for evidence_id in _known_evidence_ids(pack, asked_ids)
        if evidence_id not in covered or evidence_id in (candidate.get("evidenceIds") or [])
    ]
    for evidence_id in pool:
        if evidence_id not in chosen:
            chosen.append(evidence_id)
        if len(pool) >= 2 and len(chosen) >= 2:
            break
        if len(pool) < 2 and chosen:
            break
    if len(pool) >= 2 and len(chosen) < 2:
        chosen = pool[:2]
    return chosen[:6] or pool[:6]


def unit_ready(check: dict[str, Any]) -> bool:
    return bool(check.get("ready") and check.get("faithful") and not check.get("contradictions"))


def classify_author_answer(answer: str) -> str:
    compact = "".join(answer.strip().split()).rstrip(".!")
    if compact in STOP_ANSWERS:
        return "stop"
    if compact in SKIP_ANSWERS:
        return "skip"
    return "answer"


def only_optional_gaps(gaps: list[str]) -> bool:
    if not gaps:
        return True
    return all(any(hint in gap for hint in OPTIONAL_GAP_HINTS) for gap in gaps)


def answered_count(state: dict[str, Any], candidate_id: str) -> int:
    return sum(
        1
        for turn in state.get("turns") or []
        if turn.get("candidateId") == candidate_id and turn.get("answer")
    )


def round_answer_count(state: dict[str, Any], candidate: dict[str, Any]) -> int:
    return answered_count(state, candidate["id"]) - int(candidate.get("budgetBase") or 0)


def interview_answer_count(state: dict[str, Any]) -> int:
    return sum(1 for turn in state.get("turns") or [] if turn.get("answer"))


def questions_are_repeated(previous: str, current: str) -> bool:
    left = "".join(previous.split())
    right = "".join(current.split())
    if not left or not right:
        return False
    return left == right or left in right or right in left


def attach_progress(state: dict[str, Any]) -> dict[str, Any]:
    current_id = None
    current_questions = 0
    if state.get("currentTurnId"):
        turn = next(item for item in state["turns"] if item["id"] == state["currentTurnId"])
        current_id = turn["candidateId"]
        candidate = next(item for item in state["candidates"] if item["id"] == current_id)
        current_questions = round_answer_count(state, candidate) + 1
    remaining = [
        candidate["id"]
        for candidate in state.get("candidates") or []
        if candidate.get("status") in {"open", "interviewing"}
    ]
    state["interviewProgress"] = {
        "answeredQuestions": sum(1 for turn in state.get("turns") or [] if turn.get("answer")),
        "remainingCandidates": len(remaining),
        "currentCandidateId": current_id,
        "currentCandidateQuestion": current_questions,
        "maxQuestionsPerCandidate": MAX_INTERVIEW_QUESTIONS if state.get("evaluationPlan") else MAX_QUESTIONS_PER_CANDIDATE,
        "maxInterviewQuestions": MAX_INTERVIEW_QUESTIONS,
        "hint": "같은 질문은 다시 하지 않는다. 그만이라고 하면 인터뷰를 멈춘다.",
    }
    return state


def hold_candidate(state: dict[str, Any], candidate: dict[str, Any], reason: str) -> None:
    candidate["status"] = "held"
    candidate["followUp"] = reason
    unit = next((item for item in state.get("units") or [] if item["candidateId"] == candidate["id"]), None)
    if unit and unit.get("status") not in {"approved", "blocked"}:
        unit["status"] = "blocked"
        unit["gaps"] = list(unit.get("gaps") or []) + [reason]


def stop_interview(state: dict[str, Any], reason: str = "작성자가 인터뷰를 여기서 마치자고 했다.") -> dict[str, Any]:
    state["interviewStopped"] = True
    for candidate in state.get("candidates") or []:
        if candidate.get("status") in {"open", "interviewing"}:
            hold_candidate(state, candidate, reason)
    state["currentTurnId"] = None
    state["nextAction"] = "review_units"
    return attach_progress(state)


def _candidates_from_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = []
    for index, item in enumerate(items, start=1):
        candidates.append(
            {
                "id": item.get("id") or f"C{index}",
                "title": item["title"],
                "question": item["why"],
                "evidenceIds": item.get("evidence_ids", []),
                "priority": item.get("priority", "medium"),
                "needsCrossCheck": bool(item.get("needs_cross_check")),
                "status": "open",
                "probeStep": 0,
                "followUp": "",
            }
        )
    return candidates


def review_draft(
    pack: DomainPack,
    model: ModelClient,
    draft_markdown: str,
    signals: list[dict[str, Any]],
    predictions: dict | None = None,
    context: dict | None = None,
) -> dict[str, Any]:
    review = model.complete_json(
        SYSTEM,
        json.dumps(
            {
                "task": "review_draft",
                **({"discovery": context} if context else {}),
                **({"baseline_predictions": predictions,
                    "review_policy": "대조 결과의 차이는 입력 누락, 정책 시점, 실행 오류부터 점검한다. "
                                     "문서만 있으면 가상 사례로 구분 가능한 기준만 gaps에 넣고 기록을 지어내지 않는다."}
                   if predictions is not None else {}),
                "domain": pack.title,
                "draft": draft_markdown,
                "procedure_steps": procedure_step_refs(draft_markdown),
                "explicit_rules": pack.explicit_rules,
                "signals": signals,
                "evidence": pack.public_evidence(),
            },
            ensure_ascii=False,
        ),
        DRAFT_REVIEW_SCHEMA,
    )
    covered = set(_known_evidence_ids(pack, review.get("covered_evidence_ids") or []))
    gaps = [
        item for item in review.get("gaps") or []
        if not item.get("evidence_ids") or not covered.issuperset(item["evidence_ids"])
    ]
    inferred = list(review.get("inferred_units") or [])
    if predictions is not None:
        for unit in inferred:
            if not unit.get("evidence_ids") or not set(unit["evidence_ids"]) <= pack.evidence_by_id().keys():
                raise ValueError("추론 단위에는 실제 탐색 기록의 근거가 필요합니다.")
    sufficient = bool(review.get("sufficient_without_tacit")) and not gaps and not inferred
    return {
        "sufficientWithoutTacit": sufficient,
        "explicitRules": list(review.get("explicit_rules") or []),
        "coveredEvidenceIds": list(review.get("covered_evidence_ids") or []),
        "summary": review.get("summary") or "",
        "inferredUnits": inferred,
        **({"informationNeeds": proposed_lookups(review, pack, draft_markdown)} if context else {}),
        "gaps": gaps,
    }


def _inferred_candidates_and_units(inferred: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candidates = []
    units = []
    for index, item in enumerate(inferred, start=1):
        candidate_id = item.get("id") or f"I{index}"
        evidence_ids = list(item.get("evidence_ids") or [])
        candidates.append(
            {
                "id": candidate_id,
                "title": item.get("title") or item["claim"],
                "question": item["claim"],
                "evidenceIds": evidence_ids,
                "priority": "high",
                "needsCrossCheck": False,
                "status": "confirmed",
                "probeStep": 0,
                "followUp": "",
            }
        )
        units.append(
            {
                "id": f"KU-{candidate_id}",
                "candidateId": candidate_id,
                "claim": item["claim"],
                "appliesWhen": item.get("applies_when") or [],
                "doesNotApplyWhen": item.get("does_not_apply_when") or [],
                "signals": item.get("signals") or [],
                "action": item.get("action") or "",
                "noviceMistake": item.get("novice_mistake") or "",
                "procedureStep": item.get("procedure_step") or "",
                "gaps": [],
                "status": "ready_for_approval",
                "inferred": True,
                "sources": [f"기록: {evidence_id}" for evidence_id in evidence_ids],
            }
        )
    return candidates, units


def start_session(
    pack: DomainPack,
    model: ModelClient,
    mode: str,
    draft_markdown: str = "",
    plan: dict | None = None,
) -> dict[str, Any]:
    signals = observe_signals(pack)
    draft_review = None
    inferred_candidates: list[dict[str, Any]] = []
    inferred_units: list[dict[str, Any]] = []
    if draft_markdown.strip():
        predictions = discovery_predictions(pack, model, draft_markdown, plan) if plan else None
        context = discovery_context(pack, draft_markdown, plan["decisionSpec"]) if plan else None
        draft_review = review_draft(pack, model, draft_markdown, signals, predictions, context)
        inferred_candidates, inferred_units = _inferred_candidates_and_units(draft_review["inferredUnits"])
        items = draft_review["gaps"]
    else:
        proposal = model.complete_json(
            SYSTEM,
            json.dumps(
                {
                    "task": "propose_candidates",
                    "domain": pack.title,
                    "explicit_rules": pack.explicit_rules,
                    "signals": signals,
                    "evidence": pack.public_evidence(),
                },
                ensure_ascii=False,
            ),
            CANDIDATES_SCHEMA,
        )
        items = list(proposal.get("candidates") or [])
    ask_candidates = _candidates_from_items(items)
    candidates = inferred_candidates + ask_candidates
    state = {
        "domain": pack.id,
        "mode": mode,
        "model": model.name,
        "modelAssisted": model.name in {"bedrock", "host"},
        "judge": "host" if model.name == "host" else model.name,
        "signals": signals,
        "draftMarkdown": draft_markdown,
        "draftReview": draft_review,
        "candidates": candidates,
        "units": inferred_units,
        "conflicts": [],
        "turns": [],
        "currentTurnId": None,
        "nextAction": "ask_same_expert" if ask_candidates else "check_sufficiency",
        "publishedUnitIds": [],
        "recovery": [],
        "applyResult": None,
        "quotes": pack.evidence,
    }
    if plan:
        state["evaluationPlan"] = plan
        state["discovery"] = context
        state["informationNeeds"] = list(draft_review["informationNeeds"])
        state["discoveryPredictions"] = predictions
        if len({c["id"] for c in candidates}) != len(candidates):
            raise ValueError("후보 ID는 고유해야 합니다.")
    if not ask_candidates:
        state["recovery"] = evaluate_recovery(pack, state)
        return attach_progress(state)
    return open_next_question(pack, model, state)


def _open_candidate(state: dict[str, Any]) -> dict[str, Any] | None:
    order = {"interviewing": 0, "open": 1}
    ranked = [
        item
        for item in state["candidates"]
        if item["status"] in order
    ]
    ranked.sort(key=lambda item: (order[item["status"]], item["priority"] != "high", item["id"]))
    return ranked[0] if ranked else None


def open_next_question(pack: DomainPack, model: ModelClient, state: dict[str, Any]) -> dict[str, Any]:
    if interview_answer_count(state) >= MAX_INTERVIEW_QUESTIONS:
        return stop_interview(state, "세션의 인터뷰 질문 한도에 도달했다.")
    while candidate := _open_candidate(state):
        if state.get("evaluationPlan"):
            _open_probe(pack, model, state)
            if state["currentTurnId"]:
                return attach_progress(state)
            break
        if _try_question(pack, model, state, candidate):
            return attach_progress(state)
    state["currentTurnId"] = None
    needs_review = state["units"] or state["conflicts"] or state.get("draftReview")
    state["nextAction"] = "check_sufficiency" if needs_review else "stop"
    state["recovery"] = evaluate_recovery(pack, state)
    return attach_progress(state)


def _open_probe(pack: DomainPack, model: ModelClient, state: dict) -> None:
    pending = [c for c in state["candidates"] if c["status"] in ("open", "interviewing")]
    resolved, best = select_probe(pack, model, state, pending)
    state["currentTurnId"] = None
    for candidate in pending:
        if candidate["id"] in resolved and candidate["status"] == "open":
            candidate["status"] = "confirmed"
            candidate["followUp"] = "기존 근거로 질문 생략"
        elif candidate["id"] in resolved or not best:
            hold_candidate(state, candidate, "행동을 구분할 수 있는 새 사례가 없다.")
    if not best:
        return
    _, candidate, question, scenario, forecasts = best
    candidate["status"] = "interviewing"
    turn = {
        "id": f"T-{len(state['turns']) + 1}", "candidateId": candidate["id"],
        "expert": pack.experts[0]["name"], "question": question, "scenario": scenario,
        "evidence": [], "evidenceIds": [], "answer": None,
    }
    register(state, turn, forecasts)
    state["turns"].append(turn)
    state["currentTurnId"] = turn["id"]
    state["nextAction"] = "ask_same_expert"


def _try_question(
    pack: DomainPack, model: ModelClient, state: dict[str, Any], candidate: dict[str, Any]
) -> bool:
    """Open a turn only when the candidate still needs an author's decision."""
    expert = pack.experts[0]["name"]
    if candidate["needsCrossCheck"] and candidate["probeStep"] >= 1:
        answered = {
            turn["expert"]
            for turn in state["turns"]
            if turn["candidateId"] == candidate["id"] and turn.get("answer")
        }
        cross = next((item["name"] for item in pack.experts if item["role"] == "cross_check"), None)
        if cross and cross not in answered and pack.experts[0]["name"] in answered:
            expert = cross

    review = state.get("draftReview") or {}
    covered_ids = set(review.get("coveredEvidenceIds") or [])
    contrast_ids = [
        evidence_id
        for evidence_id in contrast_evidence_ids(pack, candidate)
        if evidence_id not in covered_ids or evidence_id in (candidate.get("evidenceIds") or [])
    ]
    context = {}
    if review:
        context = {
            "draft": state["draftMarkdown"],
            "explicit_rules": list(dict.fromkeys(pack.explicit_rules + (review.get("explicitRules") or []))),
            "covered_evidence_ids": review.get("coveredEvidenceIds") or [],
            "known_units": [
                unit for unit in state["units"]
                if unit["status"] in {"ready_for_approval", "approved"}
            ],
            "previous_answers": [
                {key: turn[key] for key in ("candidateId", "question", "answer")}
                for turn in state["turns"] if turn.get("answer")
            ],
        }
    asked = model.complete_json(
        SYSTEM + DRAFT_QUESTION_POLICY if review else SYSTEM,
        json.dumps(
            {
                "task": "ask_question",
                **context,
                "candidate": candidate,
                "expert": expert,
                "interview_policy": INTERVIEW_POLICY,
                "follow_up": candidate.get("followUp") or "",
                "question_budget": {
                    "asked": round_answer_count(state, candidate),
                    "max": MAX_QUESTIONS_PER_CANDIDATE,
                },
                "prior_turns": [
                    turn for turn in state["turns"] if turn["candidateId"] == candidate["id"]
                ],
                "asked_questions": [turn["question"] for turn in state.get("turns") or []],
                "evidence": _evidence_slice(pack, contrast_ids) or pack.public_evidence()[:6],
            },
            ensure_ascii=False,
        ),
        DRAFT_QUESTION_SCHEMA if review else QUESTION_SCHEMA,
    )
    # Older sessions can replay a judgment submitted under the previous schema.
    if review and "decision_options" in asked:
        options = asked["decision_options"]
        if not isinstance(options, list) or not all(isinstance(item, str) for item in options):
            raise ValueError("decision_options에는 행동을 문자열 배열로 넣어야 합니다.")
        distinct = {"".join(item.split()).casefold() for item in options if item.strip()}
        reason = asked.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("질문 또는 생략의 근거가 필요합니다.")
        if len(distinct) < 2:
            hold_candidate(state, candidate, reason)
            return False
    if not isinstance(asked.get("question"), str) or not asked["question"].strip():
        raise ValueError("질문할 때는 question에 질문을 넣어야 합니다.")
    if any(
        turn.get("expert") == expert and questions_are_repeated(turn["question"], asked["question"])
        for turn in state.get("turns") or []
    ):
        hold_candidate(state, candidate, "같은 질문을 반복하지 않기 위해 이 후보를 보류했다.")
        return False
    evidence_ids = normalize_question_evidence(
        pack,
        candidate,
        asked.get("evidence_ids") or [],
        covered_ids,
    )
    candidate["status"] = "interviewing"
    turn = {
        "id": f"T-{len(state['turns']) + 1}",
        "candidateId": candidate["id"],
        "expert": expert,
        "question": asked["question"],
        "evidenceIds": evidence_ids,
        "evidence": _evidence_slice(pack, evidence_ids),
        "answer": None,
    }
    state["turns"].append(turn)
    state["currentTurnId"] = turn["id"]
    state["nextAction"] = "cross_check" if expert != pack.experts[0]["name"] else "ask_same_expert"
    return True


def apply_answer(
    pack: DomainPack,
    model: ModelClient,
    state: dict[str, Any],
    answer: str,
) -> dict[str, Any]:
    if not state.get("currentTurnId"):
        raise ValueError("답변을 기다리는 질문이 없습니다.")
    turn = next(item for item in state["turns"] if item["id"] == state["currentTurnId"])
    turn["answer"] = answer
    candidate = next(item for item in state["candidates"] if item["id"] == turn["candidateId"])
    intent = classify_author_answer(answer)
    selected = choice(answer, turn["scenario"]) if turn.get("scenario") and intent == "answer" else None
    if selected == "패스":
        intent = "skip"
    if intent == "stop":
        return stop_interview(state)
    if intent == "skip":
        hold_candidate(state, candidate, "작성자가 이 후보를 모르겠다고 했다.")
        state["currentTurnId"] = None
        return open_next_question(pack, model, state)
    if selected:
        disposition = observe(state, turn, selected)
        record_lookup(state, turn)
        if disposition != "review":
            if disposition == "hold":
                hold_candidate(state, candidate, "이 사례의 행동만 확인되어 일반 규칙으로 확정하지 않았다.")
            state["currentTurnId"] = None
            return open_next_question(pack, model, state)
    elif turn.get("scenario"):
        record_lookup(state, turn)
    related = [item for item in state["turns"] if item["candidateId"] == candidate["id"]]

    unit_raw = model.complete_json(
        SYSTEM,
        json.dumps(
            {
                "task": "compile_unit",
                "candidate": candidate,
                "turns": related,
                "evidence": [] if turn.get("scenario") else _evidence_slice(pack, candidate["evidenceIds"][:6]),
                **({"scope": "한 번의 선택으로 일반화하지 않는다. 대조된 선택은 확인된 조건과 행동에 한정해 "
                              "승인 후보로 작성한다. 조회 요청은 출처·조회 절차로 기록하고 최종 결정을 지어내지 않는다.",
                    "remaining_hypotheses": list(active(state, candidate["id"]).values()),
                    "information_needs": [n for n in state.get("informationNeeds", []) if n.get("candidateId", candidate["id"]) == candidate["id"]]}
                   if turn.get("scenario") else {}),
                "draft": state.get("draftMarkdown") or "",
                "procedure_steps": procedure_step_refs(state.get("draftMarkdown") or ""),
            },
            ensure_ascii=False,
        ),
        UNIT_SCHEMA,
    )
    check = model.complete_json(
        SYSTEM,
        json.dumps(
            {
                "task": "check_unit",
                **({"scope": "관측하지 않은 범위로 확장하거나 조회를 승인으로 바꾸면 faithful=false로 둔다."}
                   if turn.get("scenario") else {}),
                "unit": unit_raw,
                "turns": related,
                "answers": [item.get("selectedAction", item["answer"]) for item in related if item.get("answer")],
            },
            ensure_ascii=False,
        ),
        CHECK_SCHEMA,
    )
    gaps = list(check.get("gaps") or [])
    gaps.extend(check.get("contradictions") or [])
    if check.get("ready") and not check.get("faithful"):
        gaps.append("작성자 답과 지식 단위가 다르다.")
    ready = unit_ready(check)
    if turn.get("caseOnly"):
        ready = bool(ready and not gaps and unit_raw.get("applies_when")
                     and unit_raw.get("claim") and unit_raw.get("action"))
    if (
        not ready
        and not turn.get("scenario")
        and check.get("faithful")
        and not check.get("contradictions")
        and unit_raw.get("claim")
        and unit_raw.get("action")
        and only_optional_gaps(gaps)
    ):
        ready = True
        gaps = []
    asked = round_answer_count(state, candidate)
    limit = MAX_INTERVIEW_QUESTIONS if turn.get("scenario") else MAX_QUESTIONS_PER_CANDIDATE
    if not ready and asked >= limit:
        if (not turn.get("scenario") and check.get("faithful") and unit_raw.get("claim")
                and unit_raw.get("action") and not check.get("contradictions")):
            ready = True
        else:
            hold_candidate(state, candidate, "이 후보의 질문 한도에 도달했다.")
            state["units"] = [item for item in state["units"] if item["candidateId"] != candidate["id"]]
            state["units"].append(
                {
                    "id": f"KU-{candidate['id']}",
                    "candidateId": candidate["id"],
                    "claim": unit_raw["claim"],
                    "appliesWhen": unit_raw["applies_when"],
                    "doesNotApplyWhen": unit_raw["does_not_apply_when"],
                    "signals": unit_raw["signals"],
                    "action": unit_raw["action"],
                    "noviceMistake": unit_raw["novice_mistake"],
                    "procedureStep": unit_raw.get("procedure_step") or "",
                    "gaps": gaps,
                    "status": "blocked",
                    "sources": [
                        f"{item['expert']}: {item['answer']}"
                        for item in related
                        if item.get("answer")
                    ],
                }
            )
            state["currentTurnId"] = None
            return open_next_question(pack, model, state)
    unit = {
        "id": f"KU-{candidate['id']}",
        "candidateId": candidate["id"],
        "claim": unit_raw["claim"],
        "appliesWhen": unit_raw["applies_when"],
        "doesNotApplyWhen": unit_raw["does_not_apply_when"],
        "signals": unit_raw["signals"],
        "action": unit_raw["action"],
        "noviceMistake": unit_raw["novice_mistake"],
        "procedureStep": unit_raw.get("procedure_step") or "",
        "gaps": gaps,
        "status": "ready_for_approval" if ready else "needs_revision",
        "sources": [
            f"{item['expert']}: {item.get('selectedAction', item['answer'])}"
            for item in related
            if item.get("answer")
        ],
    }
    state["units"] = [item for item in state["units"] if item["candidateId"] != candidate["id"]]
    state["units"].append(unit)

    if not ready:
        candidate["probeStep"] += 1
        candidate["followUp"] = check.get("follow_up") or (gaps[0] if gaps else "")
        candidate["status"] = "interviewing"
        state["currentTurnId"] = None
        return open_next_question(pack, model, state)

    candidate["followUp"] = ""
    if candidate["needsCrossCheck"] and state.get("evaluationPlan"):
        hold_candidate(state, candidate, "다른 전문가의 독립 확인이 필요한 판단이다.")
        state["currentTurnId"] = None
        return open_next_question(pack, model, state)
    if candidate["needsCrossCheck"]:
        cross = next((item["name"] for item in pack.experts if item["role"] == "cross_check"), None)
        cross_answered = any(
            item["candidateId"] == candidate["id"] and item["expert"] == cross and item.get("answer")
            for item in state["turns"]
        )
        if cross and not cross_answered:
            candidate["probeStep"] = max(candidate["probeStep"], 1)
            candidate["status"] = "interviewing"
            state["currentTurnId"] = None
            return open_next_question(pack, model, state)
        verdict = model.complete_json(
            SYSTEM,
            json.dumps(
                {
                    "task": "judge_conflict",
                    "turns": [
                        item
                        for item in state["turns"]
                        if item["candidateId"] == candidate["id"] and item.get("answer")
                    ],
                },
                ensure_ascii=False,
            ),
            CONFLICT_SCHEMA,
        )
        if verdict["conflict"]:
            candidate["status"] = "conflict"
            unit["status"] = "blocked"
            state["conflicts"].append(
                {
                    "id": f"X-{candidate['id']}",
                    "candidateId": candidate["id"],
                    "topic": candidate["title"],
                    "reason": verdict["reason"],
                    "positions": [
                        {"expert": item["expert"], "claim": item["answer"]}
                        for item in state["turns"]
                        if item["candidateId"] == candidate["id"] and item.get("answer")
                    ],
                    "status": "open",
                }
            )
            state["currentTurnId"] = None
            return open_next_question(pack, model, state)

    candidate["status"] = "confirmed"
    state["currentTurnId"] = None
    return open_next_question(pack, model, state)


def scripted_answer(pack: DomainPack, expert: str) -> str:
    return pack.scripted_answers.get(expert, "이 부분은 추가 확인이 필요합니다.")


def run_simulation(domain_id: str, model: ModelClient) -> dict[str, Any]:
    pack = load_pack(domain_id)
    state = start_session(pack, model, "simulate")
    for _ in range(24):
        if not state.get("currentTurnId"):
            break
        turn = next(item for item in state["turns"] if item["id"] == state["currentTurnId"])
        state = apply_answer(pack, model, state, scripted_answer(pack, turn["expert"]))
    state["recovery"] = evaluate_recovery(pack, state)
    return state


def approve_ready(
    state: dict[str, Any],
    unit_ids: list[str] | None = None,
    procedure_steps: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not unit_ids:
        raise ValueError("작성자가 확인한 지식 단위 id가 필요합니다.")
    wanted = list(dict.fromkeys(unit_ids))
    lookup = {unit["id"]: unit for unit in state.get("units") or []}
    missing = [unit_id for unit_id in wanted if unit_id not in lookup]
    if missing:
        raise ValueError(f"지식 단위를 찾을 수 없습니다: {', '.join(missing)}")
    bindings = procedure_steps or {}
    for unit_id in wanted:
        unit = lookup[unit_id]
        if unit["status"] != "ready_for_approval":
            raise ValueError(f"{unit_id}는 작성자 확인을 받을 수 있는 상태가 아닙니다.")
        if unit_id in bindings:
            unit["procedureStep"] = str(bindings[unit_id] or "").strip()
        unit["status"] = "approved"
        if unit_id not in state["publishedUnitIds"]:
            state["publishedUnitIds"].append(unit_id)
    state["nextAction"] = "stop"
    return invalidate_replay(state, reset_usable=True)


def revise_unit(
    pack: DomainPack,
    model: ModelClient,
    state: dict[str, Any],
    unit_id: str,
) -> dict[str, Any]:
    unit = next((item for item in state.get("units") or [] if item["id"] == unit_id), None)
    if unit is None:
        raise ValueError(f"지식 단위를 찾을 수 없습니다: {unit_id}")
    if unit["status"] not in {"ready_for_approval", "needs_revision", "approved"}:
        raise ValueError(f"{unit_id}는 다시 물을 수 있는 상태가 아닙니다.")
    candidate = next(item for item in state["candidates"] if item["id"] == unit["candidateId"])
    unit["status"] = "needs_revision"
    if unit_id in state.get("publishedUnitIds", []):
        state["publishedUnitIds"] = [item for item in state["publishedUnitIds"] if item != unit_id]
    candidate["status"] = "interviewing"
    candidate["budgetBase"] = answered_count(state, candidate["id"])
    candidate["followUp"] = "작성자가 지식 단위를 다시 확인해 달라고 했다. 답과 다른 부분을 고쳐라."
    state["currentTurnId"] = None
    invalidate_replay(state, reset_usable=True)
    return open_next_question(pack, model, state)


def resume_extraction(pack: DomainPack, model: ModelClient, state: dict[str, Any]) -> dict[str, Any]:
    coverage = check_coverage(state)
    state["coverage"] = coverage
    if state.get("interviewStopped") or state.get("currentTurnId"):
        return attach_progress(state)
    existing_ids = {candidate["id"] for candidate in state.get("candidates") or []}

    examined_evidence = {
        evidence_id
        for candidate in state.get("candidates") or []
        for evidence_id in candidate.get("evidenceIds") or []
    }
    examined_evidence.update((state.get("draftReview") or {}).get("coveredEvidenceIds") or [])

    points = {point["id"]: point for point in decision_points(state)}
    for point_id in coverage.get("missingDecisionPoints") or []:
        point = points.get(point_id)
        if point is None:
            continue
        point_evidence = set(point.get("evidenceIds") or [])
        if point_evidence & examined_evidence:
            continue
        candidate_id = f"M-{point_id}".replace(":", "-")
        if candidate_id in existing_ids:
            candidate = next(item for item in state["candidates"] if item["id"] == candidate_id)
            if candidate["status"] in {"confirmed", "conflict", "held"}:
                continue
            candidate["status"] = "open"
            continue
        state["candidates"].append(
            {
                "id": candidate_id,
                "title": f"빠진 결정 지점 {point_id}",
                "question": "이 결정 지점의 판단 기준을 확인한다.",
                "evidenceIds": list(point.get("evidenceIds") or []),
                "priority": "high",
                "needsCrossCheck": False,
                "status": "open",
                "probeStep": 0,
                "followUp": "",
            }
        )
        existing_ids.add(candidate_id)

    if not _open_candidate(state):
        state["nextAction"] = "check_sufficiency"
        return attach_progress(state)
    if state.get("evaluationPlan"):
        invalidate_replay(state, reset_usable=True)
    return open_next_question(pack, model, state)


def evaluate_recovery(pack: DomainPack, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Post-hoc evaluation only. Hidden rules are not sent to the model."""
    blob = json.dumps(
        {"units": state["units"], "conflicts": state["conflicts"], "candidates": state["candidates"]},
        ensure_ascii=False,
    )
    results = []
    for rule in pack.hidden_rules:
        tokens = [token for token in rule["statement"].replace(",", " ").split() if len(token) >= 2]
        hits = sum(1 for token in tokens if token in blob)
        results.append(
            {
                "ruleId": rule["id"],
                "recovered": hits >= max(3, len(tokens) // 4),
                "overlap": hits,
            }
        )
    return results
