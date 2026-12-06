"""Which Gemini model the agents use.

Set GEMINI_MODEL in .env (or the environment) to change it. When it is not
set, the agents use DEFAULT_GEMINI_MODEL, the model the recorded benchmarks
were run on.
"""
import os

from google.genai import types

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


def get_gemini_model() -> str:
    """Return GEMINI_MODEL from the environment, or the default if unset or blank."""
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL


def minimal_thinking_config(model: str) -> types.ThinkingConfig:
    """The least thinking the model accepts.

    Gemini 2.x models take thinking_budget=0 (thinking off). Some later models,
    such as gemini-3.5-flash-lite, reject thinking_budget=0 with a bare
    400 INVALID_ARGUMENT, so they get thinking_level=MINIMAL instead.
    """
    if model.startswith("gemini-2"):
        return types.ThinkingConfig(thinking_budget=0)
    return types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)
