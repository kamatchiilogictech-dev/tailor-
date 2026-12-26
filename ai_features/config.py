"""Central AI configuration. Add a language here (plus its texts in texts.py)."""
import os

LANGUAGES = {
    "en": {"name": "English", "speech": "en-IN"},
    "ta": {"name": "தமிழ்", "speech": "ta-IN"},
}
APPROACHING_DAYS = 3
REMINDER_COOLDOWN_HOURS = 24


def llm_settings() -> dict:
    return {
        "provider": (os.getenv("AI_PROVIDER") or "anthropic").strip().lower(),
        "key": (os.getenv("AI_API_KEY") or "").strip(),
        "model": (os.getenv("AI_MODEL") or "claude-haiku-5-5").strip(),
        "base_url": (os.getenv("AI_BASE_URL") or "").strip().rstrip("/"),
        "timeout": float(os.getenv("AI_TIMEOUT_SECONDS") or 20),
    }
