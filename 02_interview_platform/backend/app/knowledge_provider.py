"""Host-owned optional public KB provider selection."""
import importlib
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


class KnowledgeCatalog:
    """Trusted topic configuration and immutable clients, shared by the host.

    Unknown topics have no provider. A session pins both ID and content version;
    changing the server configuration never silently changes an old interview.
    """
    def __init__(self, configured=None):
        self.providers = {}
        self.providers_by_id = {}
        self.providers_by_path = {}
        self.topics = {}
        if os.getenv("KNOWLEDGE_AUTO_TOPICS", "true").lower() == "true":
            try:
                from domain_knowledge import RetrievalClient
                client = RetrievalClient()
                self.register(client)
                self.providers_by_id["vortex"] = client
            except ImportError:
                pass  # 03 is optional, including in a clean installation.
            except Exception:
                logger.exception("Built-in knowledge unavailable; topics remain usable")
        if configured is not None:
            self.register(configured)
        # Optional additional packages. Paths/factories are server configuration,
        # never accepted from participant input.
        path = os.getenv("KNOWLEDGE_TOPICS_PATH", "").strip()
        if path:
            import json
            try:
                entries = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                for entry in entries:
                    module, factory = entry.get("provider", "domain_knowledge:RetrievalClient").split(":", 1)
                    create = getattr(importlib.import_module(module), factory)
                    package = entry.get("kb_path")
                    if package:
                        package = str((Path(path).resolve().parent / package).resolve())
                    client = create(kb_path=package) if package else create()
                    self.register(client, entry.get("topics"))
            except Exception:
                logger.exception("Topic knowledge configuration unavailable")

    def register(self, provider, topics=None):
        try:
            description = provider.describe() or {}
            identity = (description["kb_id"], description["kb_version"])
            self.providers[identity] = provider
            if description.get("kb_id") == "vortex-example" and "vortex" not in self.providers_by_id:
                self.providers_by_id["vortex"] = provider
            for topic in topics or description.get("topic_aliases", []):
                self.topics[topic.strip().casefold()] = (topic, identity)
        except Exception:
            logger.exception("Knowledge description unavailable; leaving topic unbound")

    def register_by_id(self, kb_id: str, provider):
        """Register a provider under an admin knowledge_base_id without polluting global topic aliases."""
        if not kb_id or provider is None:
            return None
        try:
            description = provider.describe() or {}
            identity = (description["kb_id"], description["kb_version"])
            self.providers[identity] = provider
            self.providers_by_id[kb_id] = provider
            return description
        except Exception:
            logger.warning("Failed to register knowledge provider for kb_id=%s", kb_id, exc_info=True)
            return None

    def unregister_by_id(self, kb_id: str):
        """Remove a provider registered under an admin knowledge_base_id."""
        provider = self.providers_by_id.pop(kb_id, None)
        if provider is None:
            return
        try:
            description = provider.describe() or {}
            identity = (description.get("kb_id"), description.get("kb_version"))
            still_referenced = (
                any(ident == identity for _, ident in self.topics.values())
                or any(p is provider for p in self.providers_by_id.values())
            )
            if not still_referenced:
                self.providers.pop(identity, None)
        except Exception:
            pass

    def get_by_id(self, kb_id: str):
        return self.providers_by_id.get(kb_id)

    def _load_custom_provider(self, kb_id: str, file_path: str, *, historical=False):
        if not file_path:
            return None
        target = Path(file_path)
        if not target.exists():
            logger.warning("Custom knowledge base path does not exist for kb_id=%s: %s", kb_id, file_path)
            return None
        try:
            from domain_knowledge import RetrievalClient
            try:
                client = RetrievalClient(kb_path=str(target))
            except Exception:
                from .kb_parser import resolve_extracted_root
                eff_root = resolve_extracted_root(target)
                if eff_root == target:
                    raise
                client = RetrievalClient(kb_path=str(eff_root))
            if not historical and self.register_by_id(kb_id, client) is None:
                return None
            return client
        except ImportError:
            logger.warning("domain_knowledge package unavailable; cannot load custom kb_id=%s", kb_id)
            return None
        except Exception:
            logger.warning("Failed to load custom knowledge base kb_id=%s from %s", kb_id, file_path, exc_info=True)
            return None

    def register_custom_kb(self, kb_id: str, file_path: str):
        """Load (or reload) a custom uploaded KB directory into the catalog safely."""
        self.unregister_by_id(kb_id)
        return self._load_custom_provider(kb_id, file_path)

    def _ensure_builtin_vortex(self):
        provider = self.providers_by_id.get("vortex")
        if provider is not None:
            return provider
        for existing in self.providers.values():
            try:
                if (existing.describe() or {}).get("kb_id") == "vortex-example":
                    self.providers_by_id["vortex"] = existing
                    return existing
            except Exception:
                continue
        try:
            from domain_knowledge import RetrievalClient
            client = RetrievalClient()
            self.register_by_id("vortex", client)
            return client
        except Exception:
            logger.warning("Built-in vortex knowledge provider unavailable", exc_info=True)
            return None

    def bind(self, topic):
        item = self.topics.get(topic.strip().casefold())
        if item is None:
            return {"status": "none"}
        return {"status": "bound", "kb_id": item[1][0], "kb_version": item[1][1]}

    def bind_kb_id(self, kb_id: str | None, file_path: str | None = None, *, source_id=None):
        """Bind a session explicitly by admin KnowledgeBase.id and optional extracted directory path."""
        if not kb_id or kb_id == "none":
            return {"status": "none"}
        if kb_id == "vortex" or (source_id == "vortex" and not file_path):
            provider = self._ensure_builtin_vortex()
            if provider is None:
                return {"status": "none"}
            desc = provider.describe() or {}
            return {
                "status": "bound",
                "kb_id": desc["kb_id"],
                "kb_version": desc["kb_version"],
                "admin_kb_id": kb_id,
            }
        provider = self.providers_by_id.get(kb_id)
        if provider is None and file_path:
            provider = self._load_custom_provider(kb_id, file_path)
        if provider is None and source_id and not file_path:
            provider = next((self.providers[identity] for identity in reversed(self.providers)
                             if identity[0] == source_id), None)
        if provider is None:
            return {"status": "none"}
        try:
            desc = provider.describe() or {}
            binding = {
                "status": "bound",
                "kb_id": desc["kb_id"],
                "kb_version": desc["kb_version"],
                "admin_kb_id": kb_id,
            }
            if file_path:
                binding["file_path"] = str(file_path)
                self.providers_by_path[(str(file_path), (desc["kb_id"], desc["kb_version"]))] = provider
            return binding
        except Exception:
            logger.warning("Knowledge description failed during bind_kb_id for kb_id=%s", kb_id, exc_info=True)
            return {"status": "none"}

    def for_study(self, study):
        binding = (study or {}).get("knowledge_binding") or {}
        if binding.get("status") != "bound":
            return None
        identity = (binding.get("kb_id"), binding.get("kb_version"))
        admin_kb_id = binding.get("admin_kb_id")
        path = binding.get("file_path")
        if path:
            key = (path, identity)
            provider = self.providers_by_path.get(key)
            if provider is None:
                provider = self._load_custom_provider(admin_kb_id, path, historical=True)
                if provider is not None:
                    desc = provider.describe()
                    if (desc.get("kb_id"), desc.get("kb_version")) == identity:
                        self.providers_by_path[key] = provider
                    else:
                        return None
            return provider
        if identity[0] == "vortex-example" and identity not in self.providers:
            self._ensure_builtin_vortex()
        return self.providers.get(identity)

    def list_topics(self):
        return [{"title": title, "knowledge": {"kb_id": identity[0], "kb_version": identity[1]}}
                for title, identity in self.topics.values()]


async def session_provider(api, sid):
    async with api.Session() as db:
        row = await db.get(api.Interview, sid)
        return api.app.state.knowledge_catalog.for_study(row.study or {}) if row else None


def load_provider():
    target = os.getenv("KNOWLEDGE_PROVIDER", "").strip()
    if not target:
        return None
    try:
        module, factory = target.split(":", 1)
        create = getattr(importlib.import_module(module), factory)
        path = os.getenv("KB_PATH", "").strip()
        return create(kb_path=path) if path else create()
    except Exception:
        logger.exception("Knowledge provider initialization failed; continuing without it")
        return None
