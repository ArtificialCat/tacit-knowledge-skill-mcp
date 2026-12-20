from __future__ import annotations

import argparse
import json

from .agent import handle
from .llm import BedrockModel


def main() -> None:
    parser = argparse.ArgumentParser(description="Tacit knowledge harness")
    parser.add_argument("action", choices=["simulate", "list_domains", "start"])
    parser.add_argument("--domain", default="renewal_quotes")
    args = parser.parse_args()
    try:
        result = handle({"action": args.action, "domain": args.domain}, BedrockModel())
    except Exception as exc:  # noqa: BLE001 - CLI should show the Bedrock failure plainly
        raise SystemExit(str(exc)) from exc
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
