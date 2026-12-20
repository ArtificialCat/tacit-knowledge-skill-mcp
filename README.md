# 암묵지 추출 에이전트 하네스

Business Skill 작성 MCP의 기본 실행기는 **호스트 LLM**이다. Grok, Claude Code, Codex 같은 호스트가 추출 후보, 인터뷰 질문, 판단 규칙과 충돌을 검토한다. **이 흐름에는 AWS 설정이나 Bedrock 자격 증명이 필요 없다.**

## MCP 실행

저장소 루트에서 다음 명령으로 MCP 서버를 실행한다.

```bash
uv sync
HARNESS_JUDGE=host PYTHONPATH=src uv run python -m tacit_harness.mcp_server
```

Grok에서는 [설정 예시](.grok/config.example.toml)를 `.grok/config.toml`로 복사해 사용할 수 있다. 다른 호스트는 [MCP 연결 방법](.grok/skills/create-business-skill/references/mcp-hosts.md)을 참고한다.

MCP가 `pendingJudgment`를 반환하면 호스트 LLM이 과제를 판단해 `submit_judgment`로 결과를 제출한다. MCP는 세션을 저장하고, 답에 따라 다음 질문을 고르고, 비교 결과를 집계한다.

작성 절차는 [`.grok/skills/create-business-skill/SKILL.md`](.grok/skills/create-business-skill/SKILL.md)에 있다.
초안은 호스트의 `create-skill` 또는 `skill-creator`가 만든다. 초안, 기록, 이전 답변을 확인한 뒤 작성자 답에 따라 실제 행동이 달라질 때만 인터뷰한다. 인터뷰는 0~3회다. 추출 시 규칙·적용 단계·이름·설명은 함께 검토받고, 재적용 후 사용 여부는 별도로 확인한다.

- [`docs/GENERALIZATION.md`](docs/GENERALIZATION.md)
- [`docs/AWS.md`](docs/AWS.md)
- [`docs/DESIGN.md`](docs/DESIGN.md)
- [Business Skill의 전문가 판단 재현 검증 설계안](docs/BUSINESS_SKILL_VALIDATION.md)

## Business Skill 비교 평가

MCP의 `prepare_evaluation`에 초안만 주면 문서 기반 질문으로 시작한다. 시연에는 `domain="claim_review"` 또는 `"renewal_quotes"`를 사용한다. 반환된 `planId`를 `start_skill_extraction`의 `plan_id`에 넘긴다. 기존 계획 없는 호출도 유지된다.

- `preview_business_skill`은 승인된 규칙을 반영한 검토용 문서를 반환한다. 설치하거나 사용 승인을 기록하지 않는다.
- `compare_skill_versions`는 명시 규칙(V0), 기록 추론 추가(V1), 인터뷰 반영(V2)을 같은 사건에 적용한다. 고유 입력별 일치율과 유보에서 오승인으로 바뀐 건수도 표시한다. 기본값은 `runner="host"`다. 같은 호스트에서 한 비교와 내장 가상 데이터는 진단용이다.
- 검증 사건은 별도 계획 저장소에 보관한다. 서버에 등록한 로컬 파일 또는 S3 스냅샷을 `source_ref`로 읽는다. `observe_shadow`는 허용한 운영 자료를 호출당 한 번 읽어 결정 전 예측과 나중에 들어온 실제 결정을 대조한다. 원본의 판정 전 시점 복원과 호출 스케줄링은 외부에서 맡는다.

[호출 인자와 데이터 형식](.grok/skills/create-business-skill/references/mcp-hosts.md) · [두 도메인의 로컬 MCP 테스트](tests/test_planned_evaluation.py)

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_planned_evaluation.py tests/test_adaptive_evaluation.py
```

## Bedrock이 필요한 실행

독립 평가에서 `runner="bedrock"`을 선택하거나, `observe_shadow`로 운영 예측을 비교하거나, 아래 CLI와 HTTP 서버 또는 AgentCore로 실행할 때는 Bedrock 자격 증명이 필요하다. S3 자료를 읽는 경우에는 별도로 해당 S3 객체에 대한 권한이 필요하다.

```bash
PYTHONPATH=src uv run python -m tacit_harness simulate --domain renewal_quotes
PYTHONPATH=src uv run python -m tacit_harness.server
```
