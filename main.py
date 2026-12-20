"""Amazon Bedrock AgentCore entrypoint."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from tacit_harness.agent import handle

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload):
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    return handle(payload)


if __name__ == "__main__":
    app.run()
