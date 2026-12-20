from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import boto3

ROOT = Path(__file__).resolve().parents[2]
LOCAL_DIR = ROOT / "data" / "state"


def _key(identifier: str, collection: str) -> str:
    if not identifier or any(c in identifier for c in ("/", "\\", "\x00")) or identifier in {".", ".."}:
        raise ValueError("잘못된 저장소 ID입니다.")
    return f"{collection}/{identifier}.json"


def save_state(session_id: str, state: dict[str, Any], *, collection: str = "sessions") -> None:
    key = _key(session_id, collection)
    bucket = os.getenv("HARNESS_STATE_BUCKET")
    payload = json.dumps(state, ensure_ascii=False, indent=2)
    if bucket:
        boto3.client("s3").put_object(
            Bucket=bucket,
            Key=key,
            Body=payload.encode("utf-8"),
            ContentType="application/json",
        )
        return
    path = LOCAL_DIR / (f"{session_id}.json" if collection == "sessions" else key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")


def load_state(session_id: str, *, collection: str = "sessions") -> dict[str, Any] | None:
    key = _key(session_id, collection)
    bucket = os.getenv("HARNESS_STATE_BUCKET")
    if bucket:
        client = boto3.client("s3")
        try:
            obj = client.get_object(Bucket=bucket, Key=key)
        except client.exceptions.ClientError:
            return None
        return json.loads(obj["Body"].read().decode("utf-8"))
    path = LOCAL_DIR / (f"{session_id}.json" if collection == "sessions" else key)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
