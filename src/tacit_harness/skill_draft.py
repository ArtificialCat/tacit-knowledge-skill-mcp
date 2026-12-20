from __future__ import annotations

import re
from typing import Any

from .sufficiency import require_sufficiency

SKILL_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
STEP_LINE = re.compile(r"^(\d+)\.\s+(.*\S)\s*$")
ESCALATION_MARKERS = ("작성자에게 확인", "담당자에게 확인", "담당자 확인")


def resolve_skill_identity(
    state: dict[str, Any],
    skill_name: str = "",
    description: str = "",
    *,
    require_confirmed: bool = False,
) -> tuple[str, str]:
    confirmed_name = str(state.get("confirmedSkillName") or "").strip()
    confirmed_description = str(state.get("confirmedDescription") or "").strip()
    name = str(skill_name or "").strip()
    text = str(description or "").strip()
    if confirmed_name and confirmed_description:
        if name and name != confirmed_name:
            raise ValueError("확정된 스킬 이름이 바뀌었습니다. 이름을 다시 확정한 뒤 재적용하세요.")
        if text and text != confirmed_description:
            raise ValueError("확정된 스킬 설명이 바뀌었습니다. 설명을 다시 확정한 뒤 재적용하세요.")
        return confirmed_name, confirmed_description
    if require_confirmed or not name or not text:
        raise ValueError("재적용 전에 스킬 이름과 설명을 확정해야 합니다.")
    return name, text


def draft_skill(
    skill_name: str,
    description: str,
    state: dict[str, Any],
) -> str:
    name, text = resolve_skill_identity(state, skill_name, description)
    markdown = render_skill(name, text, state, require_ready=True)
    verified = state.get("verifiedSkillDocument")
    if verified and markdown != verified:
        raise ValueError("검증한 스킬 문서와 최종 초안이 다릅니다. 이름과 설명을 다시 확정한 뒤 재적용하세요.")
    return markdown


def render_skill(
    skill_name: str,
    description: str,
    state: dict[str, Any],
    *,
    require_ready: bool = True,
) -> str:
    if not SKILL_NAME.match(skill_name) or len(skill_name) < 2:
        raise ValueError("스킬 이름은 소문자, 숫자, 하이픈만 사용할 수 있습니다.")

    approved = [unit for unit in state.get("units", []) if unit.get("status") == "approved"]
    draft_markdown = (state.get("draftMarkdown") or "").strip()
    if not approved and not draft_markdown:
        raise ValueError("승인된 지식 단위가 없습니다.")
    if require_ready:
        require_sufficiency(state)

    if draft_markdown:
        markdown = _apply_identity(draft_markdown, skill_name, description)
        if approved:
            markdown = _bind_rules_to_procedure(markdown, approved)
    else:
        lines = [
            "---",
            f"name: {skill_name}",
            "description: >",
            f"  {description.strip()}",
            "---",
            "",
            f"# {state.get('domain', skill_name)}",
            "",
            "## 절차",
            "",
        ]
        if approved:
            for index, unit in enumerate(approved, start=1):
                lines.append(f"{index}. {unit.get('claim') or '승인된 판단을 적용한다.'}")
                lines.extend(_unit_under_step(unit, str(index)))
        markdown = "\n".join(lines)

    conflicts = state.get("conflicts") or []
    if conflicts:
        extra = ["## 보류된 충돌", ""]
        for conflict in conflicts:
            extra.append(
                f"- {conflict.get('topic', conflict.get('id'))}: 작성자가 결정하기 전에는 이 항목을 규칙으로 쓰지 않는다."
            )
        extra.append("")
        markdown = markdown.rstrip() + "\n\n" + "\n".join(extra)

    return markdown.rstrip() + "\n"


def _apply_identity(markdown: str, skill_name: str, description: str) -> str:
    return _apply_description(_apply_name(markdown, skill_name), description)


def _split_frontmatter(markdown: str) -> tuple[list[str], str] | None:
    if not markdown.startswith("---"):
        return None
    end = markdown.find("\n---", 3)
    if end < 0:
        return None
    return markdown[3:end].splitlines(), markdown[end:]


def _apply_name(markdown: str, skill_name: str) -> str:
    parts = _split_frontmatter(markdown)
    if parts is None:
        return markdown
    lines, body = parts
    out: list[str] = []
    replaced = False
    for line in lines:
        if line.startswith("name:"):
            out.append(f"name: {skill_name}")
            replaced = True
            continue
        out.append(line)
    if not replaced:
        if out and out[0] == "":
            out = out[1:]
        out.insert(0, f"name: {skill_name}")
    return "---\n" + "\n".join(out).strip("\n") + body


def _apply_description(markdown: str, description: str) -> str:
    text = description.strip()
    parts = _split_frontmatter(markdown)
    if not text or parts is None:
        return markdown
    lines, body = parts
    out: list[str] = []
    skipping = False
    replaced = False
    for line in lines:
        if line.startswith("description:"):
            out.append("description: >")
            for part in text.splitlines() or [text]:
                out.append(f"  {part.strip()}")
            skipping = True
            replaced = True
            continue
        if skipping:
            if line.startswith(" ") or line.startswith("\t"):
                continue
            skipping = False
        out.append(line)
    if not replaced:
        if out and out[0] == "":
            out = out[1:]
        out.append("description: >")
        out.append(f"  {text}")
    return "---\n" + "\n".join(out).strip("\n") + body


def procedure_step_refs(draft: str) -> list[dict[str, str]]:
    return [{"id": step_id, "text": text} for step_id, text, _start, _end in _procedure_steps(draft)]


def _procedure_steps(draft: str) -> list[tuple[str, str, int, int]]:
    marker = "## 절차"
    idx = draft.find(marker)
    if idx < 0:
        return []
    start = idx + len(marker)
    rest = draft[start:]
    next_heading = rest.find("\n## ")
    section = rest if next_heading < 0 else rest[:next_heading]
    steps = []
    offset = start
    for line in section.splitlines(keepends=True):
        match = STEP_LINE.match(line.strip())
        if match:
            steps.append((match.group(1), match.group(2), offset, offset + len(line)))
        offset += len(line)
    return steps


def _match_step(unit: dict[str, Any], steps: list[tuple[str, str, int, int]]) -> str | None:
    wanted = str(unit.get("procedureStep") or "").strip()
    if not wanted:
        return None
    for step_id, text, _start, _end in steps:
        if wanted == step_id or wanted == text or wanted in text:
            return step_id
    return None


def unbound_rule_ids(state: dict[str, Any]) -> list[str]:
    steps = _procedure_steps(state["draftMarkdown"])
    if not steps:
        return []
    return [u["id"] for u in state["units"] if u["status"] == "approved" and not _match_step(u, steps)]


def _bind_rules_to_procedure(draft: str, approved: list[dict[str, Any]]) -> str:
    steps = _procedure_steps(draft)
    if not steps:
        extra = ["## 절차", ""]
        for index, unit in enumerate(approved, start=1):
            extra.append(f"{index}. {unit.get('claim') or '승인된 판단을 적용한다.'}")
            extra.extend(_unit_under_step(unit, str(index)))
        return draft.rstrip() + "\n\n" + "\n".join(extra)

    grouped: dict[str, list[dict[str, Any]]] = {step_id: [] for step_id, _text, _s, _e in steps}
    unmatched: list[dict[str, Any]] = []
    for unit in approved:
        step_id = _match_step(unit, steps)
        if step_id in grouped:
            grouped[step_id].append(unit)
        else:
            unmatched.append(unit)

    pieces: list[str] = []
    cursor = 0
    for step_id, _text, start, end in steps:
        pieces.append(draft[cursor:end])
        for unit in grouped[step_id]:
            pieces.append("\n".join(_unit_under_step(unit, step_id)))
        cursor = end
    pieces.append(draft[cursor:])
    markdown = "".join(pieces)
    if unmatched:
        extra = ["## 작성자 확인이 필요한 연결", ""]
        for unit in unmatched:
            extra.append(
                f"- {unit['id']}: 절차 단계가 없거나 맞지 않아 작성자 확인이 필요하다."
            )
            extra.extend(_unit_under_step(unit, "확인"))
        markdown = markdown.rstrip() + "\n\n" + "\n".join(extra)
    return markdown


def _unit_under_step(unit: dict[str, Any], step_id: str) -> list[str]:
    lines = [
        "",
        f"   - 단계 {step_id} / {unit['id']}: {unit['claim']}",
        "     적용 시점:",
    ]
    lines.extend(f"     - {item}" for item in unit.get("appliesWhen") or ["관련 기록이 있을 때"])
    lines.append(f"     행동: {unit.get('action') or '기록된 조건을 확인한 뒤 처리한다.'}")
    exclusions, escalations = _split_exceptions(unit)
    if exclusions:
        lines.append("     적용하지 않음:")
        lines.extend(f"     - {item}" for item in exclusions)
    lines.append("     담당자 에스컬레이션:")
    if escalations:
        lines.extend(f"     - {item}" for item in escalations)
    else:
        lines.append("     - 규칙이 맞지 않으면 담당자에게 확인한다.")
    if unit.get("signals"):
        lines.append("     확인:")
        lines.extend(f"     - {item}" for item in unit["signals"])
    if unit.get("noviceMistake") and unit.get("noviceMistake") not in ESCALATION_MARKERS:
        lines.append(f"     피할 실수: {unit['noviceMistake']}")
    if unit.get("sources"):
        lines.append("     출처:")
        lines.extend(f"     - {item}" for item in unit["sources"])
    lines.append("")
    return lines


def _split_exceptions(unit: dict[str, Any]) -> tuple[list[str], list[str]]:
    exclusions: list[str] = []
    escalations: list[str] = []
    for item in unit.get("doesNotApplyWhen") or []:
        if item in ESCALATION_MARKERS or "담당자" in item or item == "작성자에게 확인":
            escalations.append(item)
        else:
            exclusions.append(item)
    return exclusions, escalations
