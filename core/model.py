"""Send one structured request to the configured command-line assistant."""

import os
import subprocess
import sys
import threading

from .settings import SETTINGS

PROVIDERS = ("codex", "claude", "session")
CLI_PROVIDERS = ("codex", "claude")
TASKS = ("company_review", "scoring", "document_plan", "document_check")
# Failures of an assistant's command that are worth a second try with the other assistant.
COMMAND_FAILURES = (subprocess.CalledProcessError, subprocess.TimeoutExpired, RuntimeError, OSError)
LIMIT_PHRASES = ("usage limit", "rate limit", "quota")

# Assistants that reported a usage limit; later requests in this process skip them.
_limited = set()
_limited_lock = threading.Lock()


def provider_for(task, environ=None, settings=None):
    """JOB_MODEL_PROVIDER wins for one run, then the task's own choice, then the default."""
    if task not in TASKS:
        raise ValueError(f"Unknown model task: {task}")
    environ = os.environ if environ is None else environ
    model = (SETTINGS if settings is None else settings).get("model", {})
    provider = environ.get("JOB_MODEL_PROVIDER") or model.get("tasks", {}).get(task) or model.get("provider", "codex")
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown model provider for {task}: {provider}. Use codex, claude or session.")
    return provider


def fallback_for(provider, environ=None, settings=None):
    """The other command-line assistant to try when this one fails, or None.

    There is none for "session", when JOB_MODEL_PROVIDER forces one assistant for the run,
    or when the setting is empty or names the same assistant.
    """
    environ = os.environ if environ is None else environ
    if provider not in CLI_PROVIDERS or environ.get("JOB_MODEL_PROVIDER"):
        return None
    fallback = (SETTINGS if settings is None else settings).get("model", {}).get("fallback") or ""
    if fallback and fallback not in CLI_PROVIDERS:
        raise ValueError(f"Unknown fallback model provider: {fallback}. Use codex or claude, or leave it empty.")
    return fallback if fallback and fallback != provider else None


def reset_fallback_memory():
    """Forget which assistants reported a usage limit."""
    with _limited_lock:
        _limited.clear()


def _text(value):
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value or "")


def reached_usage_limit(error):
    """Whether the failure's message or captured output mentions a usage limit."""
    text = " ".join((str(error), _text(getattr(error, "stderr", None)), _text(getattr(error, "output", None))))
    return any(phrase in text.lower() for phrase in LIMIT_PHRASES)


def failure_summary(error):
    """One short line: the command's last error line when it printed one, else the error itself."""
    printed = _text(getattr(error, "stderr", None)).strip().splitlines()
    if printed:
        summary = printed[-1].strip()
    elif isinstance(error, subprocess.CalledProcessError):
        summary = f"exit status {error.returncode}"
    elif isinstance(error, subprocess.TimeoutExpired):
        summary = f"no answer after {error.timeout:g} seconds"
    else:
        summary = (str(error).strip().splitlines() or [type(error).__name__])[0]
    return summary[:200]


def _notice(message):
    print(message, file=sys.stderr, flush=True)


def _send(provider, prompt, output_schema, web_search, images):
    if provider == "claude":
        from .claude import claude_json
        return claude_json(prompt, output_schema, web_search=web_search, images=images)
    from .codex import codex_json
    return codex_json(prompt, output_schema, web_search=web_search, images=images)


def model_json(prompt, output_schema, *, task, web_search=False, images=()):
    provider = provider_for(task)
    if provider == "session":
        from .handoff import handoff_json
        return handoff_json(prompt, output_schema, task=task, web_search=web_search, images=images)
    fallback = fallback_for(provider)
    if fallback and provider in _limited:
        return _send(fallback, prompt, output_schema, web_search, images)
    try:
        return _send(provider, prompt, output_schema, web_search, images)
    except COMMAND_FAILURES as error:
        if not fallback:
            raise
        if reached_usage_limit(error):
            with _limited_lock:
                first = provider not in _limited
                _limited.add(provider)
            if first:
                _notice(f"{provider} stopped (usage limit); using {fallback} for the rest of this run.")
        else:
            _notice(f"{provider} failed ({failure_summary(error)}); using {fallback} for this request.")
        try:
            return _send(fallback, prompt, output_schema, web_search, images)
        except COMMAND_FAILURES as fallback_error:
            _notice(f"{fallback} failed as well ({failure_summary(fallback_error)}); reporting the {provider} failure.")
            raise error from None
