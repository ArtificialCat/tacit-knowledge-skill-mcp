DRAFT_REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "sufficient_without_tacit": {"type": "boolean"},
        "information_needs": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "field": {"type": "string"}, "source": {"type": "string"},
                "when": {"type": "string"},
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["field", "source", "when", "evidence_ids"],
        }},
        "explicit_rules": {"type": "array", "items": {"type": "string"}},
        "covered_evidence_ids": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
        "inferred_units": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "claim": {"type": "string"},
                    "applies_when": {"type": "array", "items": {"type": "string"}},
                    "does_not_apply_when": {"type": "array", "items": {"type": "string"}},
                    "signals": {"type": "array", "items": {"type": "string"}},
                    "action": {"type": "string"},
                    "novice_mistake": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    "procedure_step": {"type": "string"},
                },
                "required": [
                    "id",
                    "title",
                    "claim",
                    "applies_when",
                    "does_not_apply_when",
                    "signals",
                    "action",
                    "novice_mistake",
                    "evidence_ids",
                ],
                "additionalProperties": False,
            },
        },
        "gaps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "why": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    "priority": {"type": "string"},
                    "needs_cross_check": {"type": "boolean"},
                },
                "required": [
                    "id",
                    "title",
                    "why",
                    "evidence_ids",
                    "priority",
                    "needs_cross_check",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": [
        "sufficient_without_tacit",
        "explicit_rules",
        "covered_evidence_ids",
        "summary",
        "inferred_units",
        "gaps",
    ],
    "additionalProperties": False,
}

CANDIDATES_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "why": {"type": "string"},
                    "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    "priority": {"type": "string"},
                    "needs_cross_check": {"type": "boolean"},
                },
                "required": [
                    "id",
                    "title",
                    "why",
                    "evidence_ids",
                    "priority",
                    "needs_cross_check",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

QUESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string"},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["question", "evidence_ids"],
    "additionalProperties": False,
}

DRAFT_QUESTION_SCHEMA = {
    **QUESTION_SCHEMA,
    "properties": {
        **QUESTION_SCHEMA["properties"],
        "decision_options": {
            "type": "array",
            "items": {"type": "string"},
            "description": "같은 상황에서 답에 따라 달라질 실제 행동들. 질문이 불필요하면 빈 배열.",
        },
        "reason": {"type": "string", "description": "작성자만 결정할 수 있는 이유 또는 질문을 생략한 근거."},
    },
    "required": [*QUESTION_SCHEMA["required"], "decision_options", "reason"],
}

UNIT_SCHEMA = {
    "type": "object",
    "properties": {
        "claim": {"type": "string"},
        "applies_when": {"type": "array", "items": {"type": "string"}},
        "does_not_apply_when": {"type": "array", "items": {"type": "string"}},
        "signals": {"type": "array", "items": {"type": "string"}},
        "action": {"type": "string"},
        "novice_mistake": {"type": "string"},
        "procedure_step": {"type": "string"},
    },
    "required": [
        "claim",
        "applies_when",
        "does_not_apply_when",
        "signals",
        "action",
        "novice_mistake",
    ],
    "additionalProperties": False,
}

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "ready": {"type": "boolean"},
        "faithful": {"type": "boolean"},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "contradictions": {"type": "array", "items": {"type": "string"}},
        "follow_up": {"type": "string"},
    },
    "required": ["ready", "faithful", "gaps", "contradictions", "follow_up"],
    "additionalProperties": False,
}

CONFLICT_SCHEMA = {
    "type": "object",
    "properties": {
        "conflict": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["conflict", "reason"],
    "additionalProperties": False,
}
