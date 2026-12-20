from __future__ import annotations

import json
import os
from typing import Any, Protocol

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError


class ModelClient(Protocol):
    name: str

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        ...


class BedrockModel:
    """Calls Amazon Bedrock Converse with a JSON schema."""

    name = "bedrock"

    def __init__(
        self,
        model_id: str | None = None,
        region: str | None = None,
    ) -> None:
        self.model_id = model_id or os.getenv(
            "BEDROCK_MODEL_ID", "global.anthropic.claude-sonnet-5-5"
        )
        self.region = region or os.getenv("AWS_REGION", "ap-northeast-2")
        self.client = boto3.client("bedrock-runtime", region_name=self.region)

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self.client.converse(
                modelId=self.model_id,
                system=[{"text": system}],
                messages=[{"role": "user", "content": [{"text": user}]}],
                inferenceConfig={"temperature": 0.2, "maxTokens": 2000},
                outputConfig={
                    "textFormat": {
                        "type": "json_schema",
                        "structure": {
                            "jsonSchema": {
                                "schema": json.dumps(schema),
                                "name": "harness_output",
                            }
                        },
                    }
                },
            )
        except (BotoCoreError, ClientError, NoCredentialsError) as exc:
            raise RuntimeError(f"Bedrock 호출에 실패했습니다: {exc}") from exc

        text = next(
            block["text"]
            for block in response["output"]["message"]["content"]
            if "text" in block
        )
        return json.loads(text)


class NeedsJudgment(Exception):
    """Raised when the host LLM must supply the next judgment."""

    def __init__(self, pending: dict[str, Any]) -> None:
        super().__init__("호스트 모델의 판단이 필요합니다.")
        self.pending = pending


class HostModel:
    """Replays judgments already submitted by the host LLM, then pauses."""

    name = "host"

    def __init__(self, inbox: list[dict[str, Any]] | None = None) -> None:
        self.inbox = list(inbox or [])
        self.index = 0
        self.pending: dict[str, Any] | None = None

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        if self.index < len(self.inbox):
            result = self.inbox[self.index]
            self.index += 1
            return result
        self.pending = {"system": system, "user": user, "schema": schema}
        raise NeedsJudgment(self.pending)


def judgment_task(user: str) -> str:
    try:
        payload = json.loads(user)
    except json.JSONDecodeError:
        return "judgment"
    task = payload.get("task")
    return task if isinstance(task, str) and task else "judgment"


def validate_judgment(result: Any, schema: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ValueError("판단 결과는 JSON 객체여야 합니다.")
    for key in schema.get("required") or []:
        if key not in result:
            raise ValueError(f"판단 결과에 {key}가 없습니다.")
    return result


class ScriptedModel:
    """Test double. Production paths must not use this as the judge."""

    name = "scripted-test-double"

    def __init__(self, responder):
        self.responder = responder
        self.calls: list[dict[str, str]] = []

    def complete_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        self.calls.append({"system": system, "user": user})
        return self.responder(system, user, schema)
