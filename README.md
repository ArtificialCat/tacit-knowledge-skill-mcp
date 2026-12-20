# 암묵지 추출 에이전트 하네스

Python 하네스가 업무 기록을 읽는다. 스킬 작성 MCP는 Grok, Claude Code, Codex 같은 호스트 LLM이 추출 후보·질문·지식 단위·충돌을 판단한다. CLI 시뮬레이션과 AgentCore 배포는 Amazon Bedrock을 사용한다.

이전 TypeScript 구현은 규칙 기반 시제품이었고, 현재 실행 경로는 Python이다.

## 실행

```bash
uv sync
PYTHONPATH=src uv run pytest
PYTHONPATH=src uv run python -m tacit_harness simulate --domain renewal_quotes
PYTHONPATH=src uv run python -m tacit_harness.server
```

시뮬레이션과 서버는 Bedrock 자격 증명이 필요하다. 모델이 판단하지 않은 결과를 성공으로 표시하지 않는다.

스킬 작성기에 붙일 때는 MCP 서버를 실행한다. 추출이 `pendingJudgment`를 반환하면 호스트 LLM이 그 과제를 판단하고 `submit_judgment`로 제출한다.

```bash
PYTHONPATH=src uv run python -m tacit_harness.mcp_server
```

작성 절차는 [`.grok/skills/create-business-skill/SKILL.md`](.grok/skills/create-business-skill/SKILL.md)에 있다.
초안은 호스트의 `create-skill` 또는 `skill-creator`가 만든다. 초안, 기록, 이전 답변을 확인한 뒤 작성자 답에 따라 실제 행동이 달라질 때만 인터뷰한다. 인터뷰는 0~3회다. 추출 시 규칙·적용 단계·이름·설명은 함께 검토받고, 재적용 후 사용 여부는 별도로 확인한다.
위키 정리는 [`.grok/skills/create-llm-wiki/SKILL.md`](.grok/skills/create-llm-wiki/SKILL.md) 하나만 사용한다.

- 일반화: [`docs/GENERALIZATION.md`](docs/GENERALIZATION.md)
- AWS: [`docs/AWS.md`](docs/AWS.md)
- 설계: [`docs/DESIGN.md`](docs/DESIGN.md)
- [Business Skill의 전문가 판단 재현 검증 설계안](docs/BUSINESS_SKILL_VALIDATION.md)

## Business Skill 비교 평가

MCP의 `prepare_evaluation`에 초안만 주면 문서 기반 질문으로 시작한다. 시연에는 `domain="claim_review"` 또는 `"renewal_quotes"`를 사용한다. 반환된 `planId`를 `start_skill_extraction`의 `plan_id`에 넘긴다. 기존 계획 없는 호출도 유지된다.

- `preview_business_skill`은 승인된 규칙을 반영한 검토용 문서를 반환한다. 설치하거나 사용 승인을 기록하지 않는다.
- `compare_skill_versions`는 명시 규칙(V0), 기록 추론 추가(V1), 인터뷰 반영(V2)을 같은 사건에 적용한다. 고유 입력별 일치율과 유보에서 오승인으로 바뀐 건수도 표시한다. 기본 호스트 실행과 내장 가상 데이터는 진단용이다. 별도 Bedrock 실행은 명시적으로 선택한다.
- 검증 사건은 별도 계획 저장소에 보관한다. 서버에 등록한 로컬 파일 또는 S3 스냅샷을 `source_ref`로 읽는다. `observe_shadow`는 허용한 운영 자료를 호출당 한 번 읽어 결정 전 예측과 나중에 들어온 실제 결정을 대조한다. 원본의 판정 전 시점 복원과 호출 스케줄링은 외부에서 맡는다.

[호출 인자와 데이터 형식](.grok/skills/create-business-skill/references/mcp-hosts.md) · [두 도메인의 로컬 MCP 테스트](tests/test_planned_evaluation.py)

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_planned_evaluation.py tests/test_adaptive_evaluation.py
```
