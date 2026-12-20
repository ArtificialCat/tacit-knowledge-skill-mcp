"""Read explicitly configured snapshots. Tool callers supply aliases, never paths."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from botocore.exceptions import BotoCoreError, ClientError


def timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("판정 전 자료에는 시각이 필요합니다.")
    dt = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
    if dt.utcoffset() is None:
        raise ValueError("시각에는 시간대가 필요합니다.")
    return dt


def _read(location: str) -> str:
    try:
        if location.startswith("s3://"):
            uri = urlsplit(location)
            obj = boto3.client("s3").get_object(Bucket=uri.netloc, Key=uri.path[1:])
            return obj["Body"].read().decode("utf-8")
        return Path(location).read_text(encoding="utf-8")
    except (OSError, UnicodeError, BotoCoreError, ClientError):
        raise ValueError("등록된 자료를 읽을 수 없습니다.") from None


def manifest(ref: str) -> dict:
    path = os.environ.get("HARNESS_SOURCES_FILE")
    config = json.loads(_read(path)).get(ref) if path else None
    if not isinstance(config, dict):
        raise ValueError("서버에 등록된 source_ref가 필요합니다.")
    return config


def read_rows(location: str) -> list[dict]:
    text = _read(location).strip()
    rows = (json.loads(text) if text.startswith("[") else
            [json.loads(line) for line in text.splitlines() if line.strip()])
    if not all(isinstance(r, dict) for r in rows):
        raise ValueError("기록은 JSON 배열 또는 JSONL 객체여야 합니다.")
    return rows


def snapshot(ref: str) -> tuple[str, list, dict]:
    config = manifest(ref)
    # The manifest author selects only pre-decision policy documents, never case notes.
    documents = [_read(path).strip() for path in config.get("policyDocuments", [])]
    rows = read_rows(config["records"]) if config.get("records") else []
    spec = config.get("decisionSpec", {})
    for row in rows:
        if timestamp(row.get("availableAt")) >= timestamp(row.get("decidedAt")):
            raise ValueError("판정 전 입력인지 확인할 수 없는 기록입니다.")
        if spec.get("policyVersion") and row.get("policyVersion") != spec["policyVersion"]:
            raise ValueError("자료의 정책 버전이 다릅니다.")
        if not config.get("allowDiscoveryMemo"):
            row.pop("memo", None)
    return "\n\n".join(documents), rows, spec
