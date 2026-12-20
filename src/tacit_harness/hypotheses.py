"""Persist evidence for competing explanations without turning a vote into a rule."""
from __future__ import annotations

import re
import unicodedata


def normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split()).casefold().rstrip("?!. ")


def choice(answer: str, scenario: dict) -> str | None:
    options = list(dict.fromkeys([*scenario["decisionOptions"], "추가 정보 확인", "기타", "패스"]))
    labels = {normalize(label): label for label in options}
    full = normalize(answer)
    if full in labels:
        return labels[full]
    if re.fullmatch(r"\d+번?", full):
        index = int(full.rstrip("번")) if len(full) < 6 else 0
        if not 1 <= index <= len(options):
            raise ValueError("해당 선택지 번호가 없습니다.")
        return options[index-1]
    marked = re.sub(r"^(?:[①-⑳]|\d+(?:번[.)]?|[.)]|\s+))", "", answer.strip())
    return labels.get(normalize(marked))


def active(state: dict, candidate_id: str) -> dict:
    return {k: h for k, h in state.get("hypotheses", {}).get(candidate_id, {}).items()
            if not h["contradictedBy"]}


def register(state: dict, turn: dict, forecasts: list[dict]) -> None:
    bank = state.setdefault("hypotheses", {}).setdefault(turn["candidateId"], {})
    for forecast in forecasts:
        key = normalize(forecast["name"])
        hypothesis = bank.setdefault(key, {
            "name": forecast["name"], "predictions": {}, "supportedBy": [], "contradictedBy": [],
            "historicalEvidence": {},
        })
        hypothesis["predictions"][turn["id"]] = forecast["action"]
        if "sourceMatch" in forecast:
            # Prior decisions may involve different experts. Keep them separate.
            hypothesis["historicalEvidence"][turn["scenario"]["source"]] = forecast["sourceMatch"]


def observe(state: dict, turn: dict, selected: str) -> str:
    """Return the next disposition for a choice without an explanation."""
    cid = turn["candidateId"]
    turn.update(caseOnly=True, selectedAction=selected)
    hypotheses = active(state, cid)
    if selected == "기타":
        return "hold"
    for h in hypotheses.values():
        action = h["predictions"].get(turn["id"])
        if action is None:
            continue
        bucket = "supportedBy" if normalize(action) == normalize(selected) else "contradictedBy"
        h[bucket].append(turn["id"])
    remaining = active(state, cid)
    if len(remaining) > 1:
        return "probe"
    if len(remaining) == 1:
        survivor = next(iter(remaining.values()))
        supported = survivor["supportedBy"]
        # A bounded conditional rule needs contrasting decisions on distinct cases.
        if len({normalize(survivor["predictions"][tid]) for tid in supported}) >= 2:
            return "review"
    return "hold"
