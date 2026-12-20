from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server import MCPServer

from .agent import handle
from .sufficiency import public_session_view

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / ".grok/skills/create-business-skill/references/skill-template.md"

mcp = MCPServer("tacit-skill-creator")


def _dump(payload: dict[str, Any]) -> str:
    result = handle(payload)
    if isinstance(result, dict) and "sessionId" in result:
        result = public_session_view(result)
    return json.dumps(result, ensure_ascii=False)


@mcp.tool()
def list_work_domains() -> str:
    """List built-in work domains that already have evidence packs."""
    return _dump({"action": "list_domains"})


@mcp.tool()
def get_skill_template() -> str:
    """Return the starter template the author can fill before tacit-knowledge extraction."""
    return TEMPLATE_PATH.read_text(encoding="utf-8")


@mcp.tool()
def prepare_evaluation(
    draft_markdown: str, domain: str = "", records_json: str = "[]", decision_spec_json: str = "{}",
    source_ref: str = "",
) -> str:
    """Freeze a draft. Use a built-in domain, documents alone, or records with a spec.
    Records have id, entity, inputs, outcome, optional memo/groupId. Spec requires
    actions and inputFields. Alternatively use a server-registered source_ref alone.
    Returns a planId without the scoring keys.
    """
    return _dump({"action": "prepare_evaluation", "draft_markdown": draft_markdown,
                  "domain": domain, "records": json.loads(records_json),
                  "decision_spec": json.loads(decision_spec_json), "source_ref": source_ref})


@mcp.tool()
def observe_shadow(session_id: str) -> str:
    """Poll the configured snapshot once. Only for authorized Bedrock inference.
    No operational writes. Returns aggregate metrics, never pending predictions.
    """
    return _dump({"action": "observe_shadow", "session_id": session_id})


@mcp.tool()
def compare_skill_versions(session_id: str, plan_id: str, runner: str = "host") -> str:
    """Compare explicit, record-derived and interview-enhanced versions. Host is a non-blind diagnostic.
    Select bedrock only for authorized isolated model calls. Finish pending judgments.
    """
    if not plan_id or runner not in ("host", "bedrock"):
        raise ValueError("plan_id와 host 또는 bedrock 실행기가 필요합니다.")
    return _dump({"action": "compare", "session_id": session_id, "plan_id": plan_id,
                  "runner": runner, "judge": "host"})


@mcp.tool()
def preview_business_skill(session_id: str) -> str:
    """Read an unverified preview and missing evidence, without approving or installing it."""
    return _dump({"action": "preview", "session_id": session_id})


@mcp.tool()
def start_skill_extraction(
    skill_name: str,
    work_title: str,
    evidence_json: str = "",
    domain: str = "",
    explicit_rules_json: str = "[]",
    expert_name: str = "작성자",
    draft_markdown: str = "",
    holdout_json: str = "",
    plan_id: str = "",
) -> str:
    """Start tacit-knowledge extraction for a skill. Review the author's draft first, then interview only the gaps."""
    payload: dict[str, Any] = {
        "action": "start",
        "mode": "live",
        "judge": "host",
        "skill_name": skill_name,
        "work_title": work_title,
        "expert_name": expert_name,
        "explicit_rules": json.loads(explicit_rules_json),
        "draft_markdown": draft_markdown,
    }
    if plan_id:
        if domain or evidence_json or holdout_json:
            raise ValueError("평가 계획과 별도의 도메인 또는 기록을 함께 넣을 수 없습니다.")
        payload["plan_id"] = plan_id
        return _dump(payload)
    if holdout_json:
        payload["holdout"] = json.loads(holdout_json)
    if evidence_json:
        payload["evidence"] = json.loads(evidence_json)
    elif domain:
        payload["domain"] = domain
    else:
        raise ValueError("domain 또는 evidence_json이 필요합니다.")
    return _dump(payload)


@mcp.tool()
def answer_extraction(session_id: str, answer: str, turn_id: str = "") -> str:
    """Send the author's answer. Pass the current turn_id to reject stale retries."""
    return _dump({"action": "answer", "session_id": session_id, "answer": answer,
                  "turn_id": turn_id, "judge": "host"})


@mcp.tool()
def get_extraction(session_id: str) -> str:
    """Read the current extraction session, including open questions and knowledge units."""
    return _dump({"action": "status", "session_id": session_id})


@mcp.tool()
def approve_extraction(session_id: str, unit_ids_json: str, procedure_steps_json: str = "") -> str:
    """Approve only the knowledge units the author confirmed. Pass a JSON array of unit ids."""
    payload = {
        "action": "approve",
        "session_id": session_id,
        "unit_ids": json.loads(unit_ids_json),
    }
    if procedure_steps_json:
        payload["procedure_steps"] = json.loads(procedure_steps_json)
    return _dump(payload)


@mcp.tool()
def revise_extraction(session_id: str, unit_id: str) -> str:
    """Reopen one knowledge unit and ask the author again when the draft does not match the answers."""
    return _dump(
        {
            "action": "revise",
            "session_id": session_id,
            "unit_id": unit_id,
            "judge": "host",
        }
    )


@mcp.tool()
def resume_extraction(session_id: str) -> str:
    """Return to interviewing only when a decision point has never been attached to a candidate."""
    return _dump({"action": "resume_extraction", "session_id": session_id, "judge": "host"})


@mcp.tool()
def check_decision_coverage(session_id: str) -> str:
    """Check whether examined candidates cover the observed decision points."""
    return _dump({"action": "check_coverage", "session_id": session_id})


@mcp.tool()
def set_holdout_cases(session_id: str, holdout_json: str) -> str:
    """Store unused replay records. Each record needs id, entity, inputs, and outcome."""
    return _dump(
        {
            "action": "set_holdout",
            "session_id": session_id,
            "holdout": json.loads(holdout_json),
        }
    )


@mcp.tool()
def record_replay_case(session_id: str, evidence_id: str, expected_decision: str) -> str:
    """Record the expected decision for one unused holdout record before replay."""
    return _dump(
        {
            "action": "record_replay_case",
            "session_id": session_id,
            "evidence_id": evidence_id,
            "expected_decision": expected_decision,
        }
    )


@mcp.tool()
def run_rule_replay(session_id: str) -> str:
    """Replay draft and approved rules on unused holdout inputs. Scoring stays in the harness."""
    return _dump({"action": "run_replay", "session_id": session_id, "judge": "host"})


@mcp.tool()
def confirm_skill_identity(session_id: str, skill_name: str, description: str) -> str:
    """Lock the author-confirmed skill name and description before replay."""
    return _dump(
        {
            "action": "confirm_identity",
            "session_id": session_id,
            "skill_name": skill_name,
            "description": description,
        }
    )


@mcp.tool()
def confirm_skill_usable(session_id: str, usable: bool) -> str:
    """Record whether the author judges the approved rules sufficient to use as a skill."""
    return _dump({"action": "confirm_usable", "session_id": session_id, "usable": usable})


@mcp.tool()
def submit_judgment(session_id: str, result_json: str) -> str:
    """Submit the host LLM judgment for the pending harness task and continue extraction."""
    return _dump(
        {
            "action": "submit_judgment",
            "session_id": session_id,
            "result_json": result_json,
            "judge": "host",
        }
    )


@mcp.tool()
def draft_business_skill(session_id: str, skill_name: str = "", description: str = "") -> str:
    """Turn approved knowledge units into a SKILL.md draft. Reuse the confirmed name and description."""
    return _dump(
        {
            "action": "draft_skill",
            "session_id": session_id,
            "skill_name": skill_name,
            "description": description,
        }
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
