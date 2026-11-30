"""Send one structured request to the configured command-line assistant."""

import os

from .settings import SETTINGS

PROVIDERS = ("codex", "claude", "session")
TASKS = ("company_review", "scoring", "document_plan", "document_check")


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


def model_json(prompt, output_schema, *, task, web_search=False, images=()):
    provider = provider_for(task)
    if provider == "session":
        from .handoff import handoff_json
        return handoff_json(prompt, output_schema, task=task, web_search=web_search, images=images)
    if provider == "claude":
        from .claude import claude_json
        return claude_json(prompt, output_schema, web_search=web_search, images=images)
    from .codex import codex_json
    return codex_json(prompt, output_schema, web_search=web_search, images=images)
