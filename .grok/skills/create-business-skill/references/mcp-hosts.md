# MCP host setup

Run the server from the repository root:

```bash
PYTHONPATH=src uv run python -m tacit_harness.mcp_server
```

Claude Desktop, Codex, and other stdio hosts can launch the same command. The server name is `tacit-skill-creator`. Judgment follows the procedure in `SKILL.md`.

For draft sessions, `ask_question` is an internal judgment. Submit `reason` and `decision_options` alongside `question` and `evidence_ids`. To skip a candidate, give the reason, an empty question and two empty arrays. Show a question only after all pending judgments finish and `currentTurnId` points to a new turn.

Tools:

- `list_work_domains`
- `get_skill_template`
- `start_skill_extraction` (`draft_markdown`: author's skill draft, `holdout_json`: unused records with `id`, `entity`, `inputs`, `outcome`)
- `answer_extraction`
- `get_extraction`
- `approve_extraction` (`unit_ids_json`: JSON array of confirmed unit ids; optional `procedure_steps_json`: object of unit id to procedure step)
- `revise_extraction`
- `resume_extraction`
- `check_decision_coverage`
- `confirm_skill_identity` (`skill_name`, `description`: author-confirmed values used by replay and the final draft)
- `set_holdout_cases` (`holdout_json`: unused records with `id`, `entity`, `inputs`, `outcome`)
- `record_replay_case`
- `run_rule_replay`
- `confirm_skill_usable`
- `submit_judgment`
- `draft_business_skill` (`skill_name` and `description` may be omitted to reuse the confirmed values)

## Planned evaluation

1. Call `prepare_evaluation(draft_markdown, domain="", records_json="[]", decision_spec_json="{}")`. Supply only the draft for document-only probes. Use `domain` alone with the draft for the local simulation packs. For existing authorized records, use the two JSON strings below. Do not ask the author to construct a validation set.
2. Call `start_skill_extraction(skill_name, work_title, plan_id=...)`. Finish pending judgments via `submit_judgment`. Each question has one turn ID. Pass it back as `turn_id` with the author's answer.
3. Check coverage and approve confirmed rules and identity. Run `compare_skill_versions(session_id, plan_id, runner="host")` or read `preview_business_skill(session_id)` without approval. Never register manual holdouts on a planned session.
4. Same-host comparison exposes the evaluation inputs to the host for prediction. It is diagnostic only. For authorized Bedrock evaluation choose `runner="bedrock"` on the first run. A repeat after changes on the same plan is a regression check. Never treat a model's own choices as expert labels.

Example record shape for `records_json` (a single record is insufficient for validation)

```json
[{"id":"R1","entity":"A","year":2025,"inputs":{"slaMet":true,"repeatCount":3},"outcome":"reject","memo":"기록된 사유"}]
```

Example `decision_spec_json` for that decision point

```json
{
  "decisionPoint": "claim.final_review",
  "inputFields": ["slaMet", "repeatCount"],
  "variationFields": ["repeatCount"],
  "actions": ["pay", "reject"],
  "approvalActions": ["pay"],
  "timeField": "year",
  "cutoff": 2026
}
```

Use a real policy identifier in `policyVersion` and an agreed positive integer `minPerAction` only when these exist. Without them comparison is diagnostic. Restrict inputs to known pre-decision scalar fields. Pass `groupId` or `parentId` to link incident variants. Omit timeField and cutoff together for an ordered group split. Avoid sending raw identifiers or confidential notes to an unauthorized model.

## Legacy replay

For sessions without a plan, set unused holdout records with pre-decision inputs and at least two distinct decisions. Never substitute outcome-bearing memos. Use `record_replay_case` only if an expected outcome is truly absent. Run `run_rule_replay`, finish pending judgments and obtain author confirmation of usability after coverage and replay pass. Recheck after any changes.

## Registered snapshots and shadow observation

The server operator sets `HARNESS_SOURCES_FILE` to a private JSON manifest. Give the host only the authorized alias. A minimal example follows.

```json
{
  "claims": {
    "records": "s3://example/claims/history.jsonl",
    "policyDocuments": ["/data/claims/policy.md"],
    "shadowEvents": "/data/claims/current.jsonl",
    "decisionSpec": {
      "decisionPoint": "claim.final_review",
      "policyVersion": "v1",
      "inputFields": ["slaMet", "repeatCount"],
      "variationFields": ["repeatCount"],
      "variationValues": {"repeatCount": [2, 3, 4]},
      "coverageSlices": {"repeated": {"repeatCount": 3}},
      "actions": ["pay", "reject"],
      "approvalActions": ["pay"],
      "timeField": "year",
      "cutoff": 2026,
      "minPerAction": 2
    }
  }
}
```

- Call `prepare_evaluation(draft_markdown, source_ref="claims")` with the alias alone alongside the draft. Use `plan_id` to load the frozen result. Supply UTF-8 JSON arrays or JSONL snapshots at exact local paths or S3 keys. Grant read access only to the approved source objects. Use a separate private state location for sessions, plans and shadow ledgers.
- Include only policy text available before decisions in `policyDocuments`. It becomes part of all three documents and can appear in the final skill. For each history record include the normal fields plus `availableAt`, `decidedAt` and the matching `policyVersion`. Timestamps must include time zones. The source owner must reconstruct the original inputs. The adapter checks timestamps and filters fields. Only enable `allowDiscoveryMemo` for sanitized discovery notes.
- Call `observe_shadow(session_id)` only with permission to observe that stream and send approved inputs to the same Bedrock model used in evaluation. The session must have passed the release checks. Poll with a single writer per session. Each call reads a snapshot containing at most one row per stable event ID for this decision point.
- Start with a row such as `{"id":"N1","policyVersion":"v1","availableAt":"2026-12-18T08:00:00Z","inputs":{"slaMet":true,"repeatCount":3}}`. After the decision, retain these fields and add `outcome` and `decidedAt`. A new event with an outcome or a prediction completed at or after decision time counts as late. Pending events remain open. Invalid snapshots fail the poll. Only aggregate metrics are returned. Operational systems and approved rules stay unchanged.
