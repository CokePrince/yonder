"""Small structural contract for an optional, host-injected public knowledge source."""
from typing import Protocol


class KnowledgeProvider(Protocol):
    def describe(self) -> dict | None: ...
    def retrieve(self, query: str, *, purpose: str, model_id: str | None = None, limit: int = 3) -> list[dict]: ...
    def resource(self, name: str) -> dict | list: ...


def knowledge_profile(provider):
    if provider is None:
        return None
    try:
        description = provider.describe()
        if not isinstance(description, dict):
            return None
        profile = {key: description[key] for key in ("kb_id", "kb_version", "domain", "description", "language")
                   if isinstance(description.get(key), str)}
        return profile or None
    except Exception:
        return None


def knowledge_identity(provider):
    if provider is None:
        return {"disabled": True}
    profile = knowledge_profile(provider) or {}
    if not profile.get("kb_id") or not profile.get("kb_version"):
        return None
    return {"kb_id": profile["kb_id"], "kb_version": profile["kb_version"]}
