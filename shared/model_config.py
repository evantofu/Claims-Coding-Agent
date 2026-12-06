"""Which Gemini model the agents use.

Set GEMINI_MODEL in .env (or the environment) to change it. When it is not
set, the agents use DEFAULT_GEMINI_MODEL, the model the recorded benchmarks
were run on.
"""
import os

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


def get_gemini_model() -> str:
    """Return GEMINI_MODEL from the environment, or the default if unset or blank."""
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
