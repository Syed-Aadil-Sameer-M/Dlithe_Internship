"""One-off manual check that your Groq setup works. Not part of the test suite.

PowerShell (this terminal only; never commit or paste your key anywhere):
    $env:GROQ_API_KEY = "gsk_..."
    python scripts/check_groq.py

Try AI_MODE=mock first to confirm the plumbing without using any quota.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.analysis import GroqSettings, LLMError, build_llm  # noqa: E402


async def main() -> int:
    settings = GroqSettings.from_env()
    print(f"mode={settings.mode} model={settings.model}")  # key is never printed
    llm = build_llm(settings)
    try:
        result = await llm.complete(
            "You write one short sentence.",
            "Say that the Groq connection works.",
        )
    except LLMError as exc:
        print(f"AI call failed: {type(exc).__name__}: {exc}")
        return 1
    print(f"reply: {result.text}")
    print(f"model={result.model} latency={result.latency_ms}ms mock={result.mock}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))