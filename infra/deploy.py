"""Package and deploy the harness to Amazon Bedrock AgentCore Runtime.

Required environment:
  AWS_REGION
  AWS_ACCOUNT_ID
  AGENTCORE_ROLE_ARN
  DEPLOY_BUCKET
Optional:
  AGENT_NAME (default tacit-knowledge-harness)
"""

from __future__ import annotations

import os
import subprocess
import zipfile
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "agentcore"


def require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"{name} 환경 변수가 필요합니다.")
    return value


def package() -> Path:
    if BUILD.exists():
        subprocess.run(["rm", "-rf", str(BUILD)], check=True)
    BUILD.mkdir(parents=True)
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--python-platform",
            "aarch64-manylinux2014",
            "--python-version",
            "3.13",
            "--target",
            str(BUILD),
            "--only-binary=:all:",
            "boto3",
            "bedrock-agentcore",
        ],
        check=True,
    )
    archive = ROOT / "build" / "deployment_package.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in BUILD.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(BUILD))
        zf.write(ROOT / "main.py", "main.py")
        package_dir = ROOT / "src" / "tacit_harness"
        for path in package_dir.rglob("*"):
            if path.is_file():
                zf.write(path, Path("tacit_harness") / path.relative_to(package_dir))
        for folder in ("domains", "data/scenario"):
            base = ROOT / folder
            for path in base.rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(ROOT))
    return archive


def main() -> None:
    region = require("AWS_REGION")
    account = require("AWS_ACCOUNT_ID")
    role = require("AGENTCORE_ROLE_ARN")
    bucket = require("DEPLOY_BUCKET")
    name = os.getenv("AGENT_NAME", "tacit-knowledge-harness")
    archive = package()
    key = f"{name}/deployment_package.zip"
    s3 = boto3.client("s3", region_name=region)
    s3.upload_file(
        str(archive),
        bucket,
        key,
        ExtraArgs={"ExpectedBucketOwner": account},
    )
    client = boto3.client("bedrock-agentcore-control", region_name=region)
    response = client.create_agent_runtime(
        agentRuntimeName=name,
        agentRuntimeArtifact={
            "codeConfiguration": {
                "code": {"s3": {"bucket": bucket, "prefix": key}},
                "runtime": "PYTHON_3_13",
                "entryPoint": ["main.py"],
            }
        },
        networkConfiguration={"networkMode": "PUBLIC"},
        roleArn=role,
        lifecycleConfiguration={
            "idleRuntimeSessionTimeout": 300,
            "maxLifetime": 1800,
        },
    )
    print(response["agentRuntimeArn"])
    print(response["status"])


if __name__ == "__main__":
    main()
