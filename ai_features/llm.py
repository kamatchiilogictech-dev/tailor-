"""Minimal LLM client (stdlib only): strict JSON output, timeout, one retry."""
import json
import logging
import re
import time
import urllib.error
import urllib.request

from .config import llm_settings

log = logging.getLogger("ai_features")
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def enabled() -> bool:
    s = llm_settings()
    # A self-hosted OpenAI-compatible server may not need a key.
    return bool(s["key"] or (s["provider"] == "openai" and s["base_url"]))


def complete_json(system: str, user: str, schema: dict):
    """Returns a dict, or None so that callers fall back to rules."""
    if not enabled():
        return None
    s = llm_settings()
    if s["provider"] == "openai":
        url = (s["base_url"] or "https://api.openai.com/v1") + "/chat/completions"
        headers = {"Authorization": f"Bearer {s['key']}"}
        body = {"model": s["model"],
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "result", "strict": True, "schema": schema}}}
    else:
        url = (s["base_url"] or "https://api.anthropic.com") + "/v1/messages"
        headers = {"x-api-key": s["key"], "anthropic-version": "2023-06-01"}
        body = {"model": s["model"], "max_tokens": 2000, "system": system,
                "messages": [{"role": "user", "content": user}],
                "output_config": {"format": {"type": "json_schema", "schema": schema}}}
    headers["content-type"] = "application/json"
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(url, json.dumps(body).encode(), headers)
            with urllib.request.urlopen(req, timeout=s["timeout"]) as res:
                data = json.load(res)
            if s["provider"] == "openai":
                text = data["choices"][0]["message"]["content"]
            else:
                text = next(b["text"] for b in data["content"] if b.get("type") == "text")
            result = json.loads(text)
            return result if isinstance(result, dict) else None
        except urllib.error.HTTPError as exc:
            log.warning("LLM HTTP %s", exc.code)  # never log prompts: customer data
            if exc.code < 500 and exc.code != 429:
                return None
        except Exception as exc:
            log.warning("LLM call failed: %s", type(exc).__name__)
        if attempt == 1:
            time.sleep(1)
    return None


def grounded(text, values: dict, required=()) -> str | None:
    """Fill placeholders with server values. Reject any number the model wrote itself."""
    if not isinstance(text, str) or not text.strip() or len(text) > 700:
        return None
    used = set(PLACEHOLDER.findall(text))
    bare = PLACEHOLDER.sub("", text)
    if used - set(values) or set(required) - used or re.search(r"[\d₹{}]|https?:|www\.", bare):
        return None
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), text).strip()
