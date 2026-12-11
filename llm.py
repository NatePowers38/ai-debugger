"""
llm.py - one place to talk to an LLM.

Both Gemini and LM Studio speak the OpenAI chat API, so switching models
is just a matter of picking a different provider name:

    from llm import ask
    ask("Say hi", provider="gemini")
    ask("Say hi", provider="lmstudio")

Your Gemini key is read from the GEMINI_API_KEY environment variable.
Never paste the key directly into code you might share or submit.
"""

import os
import re
import time

from openai import OpenAI, RateLimitError, APIError

PROVIDERS = {
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "key_env": "GEMINI_API_KEY",
        # Change this if you want a different Gemini model.
        # Run list_models("gemini") to see what your key can use.
        "model": "gemini-2.5-flash",
    },
    "lmstudio": {
        "base_url": "http://localhost:1234/v1",
        "key_env": None,  # LM Studio doesn't need a key
        # Must match the model identifier shown in LM Studio's server tab.
        "model": "qwen2.5-coder-7b-instruct",
        # Small local models sometimes repeat themselves endlessly; a fix
        # never needs more than this, so cap replies to keep runs moving.
        "max_tokens": 2048,    },
}

_clients = {}


def _client(provider):
    if provider not in _clients:
        cfg = PROVIDERS[provider]
        if cfg["key_env"]:
            key = os.environ.get(cfg["key_env"])
            if not key:
                raise RuntimeError(
                    f"Set the {cfg['key_env']} environment variable first "
                    f"(see the setup cell in the notebook)."
                )
        else:
            key = "not-needed"
        _clients[provider] = OpenAI(base_url=cfg["base_url"], api_key=key)
    return _clients[provider]


def list_models(provider="gemini"):
    """Return the model names available to you on this provider."""
    return sorted(m.id for m in _client(provider).models.list())


def ask(prompt, provider="gemini", model=None, system=None,
        temperature=0.0, max_tokens=8192, retries=5, return_reason=False):
    """
    Send one prompt, get back the reply text.

    temperature=0 makes answers as repeatable as possible, which matters
    for a fair experiment. Rate-limit errors are retried with a growing wait.

    With return_reason=True, returns (text, finish_reason). finish_reason says
    why the model stopped: "stop" = finished normally, "length" = ran out of
    tokens, anything else (e.g. "content_filter") = blocked by a filter.
    """
    model = model or PROVIDERS[provider]["model"]
    max_tokens = min(max_tokens, PROVIDERS[provider].get("max_tokens", max_tokens))
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    wait = 5
    for attempt in range(retries):
        try:
            resp = _client(provider).chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            choice = resp.choices[0]
            text = choice.message.content or ""
            if return_reason:
                return text, choice.finish_reason
            return text
        except RateLimitError:
            print(f"  rate limited, waiting {wait}s...")
            time.sleep(wait)
            wait *= 2
        except APIError as e:
            if attempt == retries - 1:
                raise
            print(f"  API error ({e}), retrying in {wait}s...")
            time.sleep(wait)
            wait *= 2
    raise RuntimeError("Gave up after repeated rate limits.")


def strip_code_fences(text):
    """Models often wrap code in ```python ... ```; pull out just the code."""
    match = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.DOTALL)
    return match.group(1) if match else text
