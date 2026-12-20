# AWS 배포

런타임은 Python 3.13, 모델 호출은 Amazon Bedrock Converse, 호스팅은 Amazon Bedrock AgentCore Runtime이다.

## 로컬

```bash
uv sync
export AWS_REGION=ap-northeast-2
export BEDROCK_MODEL_ID=global.anthropic.claude-sonnet-5-5
PYTHONPATH=src uv run python -m tacit_harness simulate --domain renewal_quotes
PYTHONPATH=src uv run python main.py
```

AgentCore 로컬 서버는 `POST /invocations`와 `GET /ping`을 연다.

```bash
curl -X POST http://localhost:8080/invocations \
  -H "Content-Type: application/json" \
  -d '{"action":"simulate","domain":"renewal_quotes"}'
```

서울 리전 `ap-northeast-2`에서 Claude Sonnet 5.5는 global inference profile `global.anthropic.claude-sonnet-5-5`를 사용한다.

## 클라우드

1. `infra/runtime-policy.json` 권한을 가진 실행 역할을 만든다.
2. 배포 zip을 올릴 S3 버킷을 준비한다.
3. 세션 상태를 남기려면 `HARNESS_STATE_BUCKET`을 런타임 환경에 넣는다.

```bash
export AWS_REGION=ap-northeast-2
export AWS_ACCOUNT_ID=...
export AGENTCORE_ROLE_ARN=arn:aws:iam::...:role/...
export DEPLOY_BUCKET=...
PYTHONPATH=src uv run python infra/deploy.py
```

배포 스크립트는 arm64 wheel을 받아 `main.py`를 진입점으로 AgentCore Runtime을 만든다. 실제 배포는 AWS 자격 증명이 있는 환경에서만 수행한다.
