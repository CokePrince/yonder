"""Small deterministic lexical lookup over the packaged public knowledge assets."""
import csv
from copy import deepcopy
import io
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
import json
import mimetypes
from .lexical import LexicalIndex


_FILES = ("sources.jsonl", "concepts.jsonl", "models.jsonl", "hypotheses_NOT_RESPONDENT_FACTS.jsonl", "usage.jsonl", "families.jsonl")
_SUPPORTED_SOURCE_TYPES = ("FIELD_CONTEXT", "DEVICE_VERIFIED", "MARKET_HYPOTHESIS", "INTERVIEW_METHOD")


class RetrievalClient:
    def __init__(self, kb_path=None, *, enabled=True):
        self._external = kb_path is not None
        self._external_mode = None
        self._enabled = enabled
        self._interview_guide = ""
        if not enabled:
            self.kb_version = None
            return
        if self._external:
            self._load_external(Path(kb_path))
            return
        self._external_mode = "builtin"
        root = files("domain_knowledge.assets")
        raw = {name: root.joinpath(name).read_bytes() for name in _FILES}
        digest = sha256()
        for name, content in raw.items():
            digest.update(name.encode("utf-8") + b"\0" + content)
        guide_file = root.joinpath("interview_guide.md")
        if guide_file.is_file():
            guide_bytes = guide_file.read_bytes()
            digest.update(b"interview_guide.md\0" + guide_bytes)
            self._interview_guide = guide_bytes.decode("utf-8-sig").strip()
        resource_raw = {}
        for key, package, name in (("asr_normalization", "domain_knowledge.asr_assets", "normalization_rules.json"),
                                   ("asr_hotwords", "domain_knowledge.asr_assets", "hotwords.csv"),
                                   ("visual_index", "domain_knowledge.visual_assets", "manifest.jsonl")):
            content = files(package).joinpath(name).read_bytes()
            digest.update(name.encode("utf-8") + b"\0" + content)
            resource_raw[key] = content.decode("utf-8-sig")
        data = {name: [json.loads(line) for line in content.decode("utf-8-sig").splitlines() if line.strip()]
                for name, content in raw.items()}
        self.sources = {item["id"]: item for item in data[_FILES[0]]}
        self.concepts, self.models, self.hypotheses, self.usage, self.families = (data[name] for name in _FILES[1:])
        self._resources = {
            "asr_normalization": json.loads(resource_raw["asr_normalization"]),
            "asr_hotwords": list(csv.DictReader(io.StringIO(resource_raw["asr_hotwords"]))),
            "visual_index": [json.loads(line) for line in resource_raw["visual_index"].splitlines() if line.strip()],
            "families": deepcopy(self.families),
        }
        if self._interview_guide:
            self._resources["interview_guide"] = {"text": self._interview_guide}
        self.kb_version = "sha256:" + digest.hexdigest()
        self._index = LexicalIndex(" ".join([item["canonical"], *item["aliases"], item["definition"]])
                                   for item in self.concepts)
        self._usage_index = LexicalIndex(" ".join([*item["terms"], item["text"]]) for item in self.usage)

    @classmethod
    def disabled(cls):
        """An explicit empty provider for installations without a knowledge base."""
        return cls(enabled=False)

    def _resolve_external_root(self, path):
        root = path.resolve()
        if root.is_dir() and not (root / "manifest.json").is_file() and not (root / "knowledge").is_dir():
            subdirs = [
                entry for entry in root.iterdir()
                if entry.is_dir() and not entry.name.startswith(".") and entry.name != "__MACOSX"
            ]
            candidates = [
                entry for entry in subdirs
                if (entry / "manifest.json").is_file() or (entry / "knowledge").is_dir()
            ]
            if len(candidates) == 1:
                return candidates[0].resolve()
        return root

    def _read_guide_value(self, raw_guide, digest):
        if not isinstance(raw_guide, str) or not raw_guide.strip():
            return ""
        if "\n" not in raw_guide and "\r" not in raw_guide:
            candidate = (self._root / raw_guide).resolve()
            if not candidate.is_relative_to(self._root):
                raise ValueError("knowledge package path escapes its root")
            if candidate.is_file():
                guide_bytes = self._read_external(raw_guide)
                digest.update(raw_guide.encode("utf-8") + b"\0" + guide_bytes)
                return guide_bytes.decode("utf-8-sig").strip()
        return raw_guide.strip()

    def _load_external_guide(self, digest, *, manifest_guide=None, prefer_manifest=True):
        file_candidates = ("interview_guide.md", "knowledge/interview_guide.md") if prefer_manifest else ("knowledge/interview_guide.md", "interview_guide.md")
        if prefer_manifest:
            guide = self._read_guide_value(manifest_guide, digest)
            if guide:
                return guide
        for rel in file_candidates:
            if (self._root / rel).is_file():
                guide_bytes = self._read_external(rel)
                digest.update(rel.encode("utf-8") + b"\0" + guide_bytes)
                return guide_bytes.decode("utf-8-sig").strip()
        if not prefer_manifest:
            return self._read_guide_value(manifest_guide, digest)
        return ""

    def _load_external(self, path):
        self._root = self._resolve_external_root(path)
        has_manifest = (self._root / "manifest.json").is_file()
        has_knowledge = (self._root / "knowledge").is_dir()
        if has_manifest:
            manifest_bytes = self._read_external("manifest.json")
            manifest = json.loads(manifest_bytes.decode("utf-8-sig"))
            if not isinstance(manifest, dict):
                raise ValueError("knowledge package manifest must be a JSON object")
            if "records" in manifest or not has_knowledge:
                self._load_external_records(manifest_bytes, manifest)
                return
            self._load_external_standard(manifest_bytes=manifest_bytes, manifest=manifest)
            return
        if has_knowledge:
            self._load_external_standard(manifest_bytes=None, manifest={})
            return
        # Fall back to reading manifest.json so missing-root errors stay consistent.
        self._read_external("manifest.json")

    def _load_external_records(self, manifest_bytes, manifest):
        self._external_mode = "records"
        self._manifest = manifest
        if self._manifest.get("schema_version") != 1:
            raise ValueError("unsupported knowledge package schema_version")
        for key in ("kb_id", "domain", "description", "records"):
            if not self._manifest.get(key):
                raise ValueError(f"knowledge package missing {key}")
        data = self._read_external(self._manifest["records"])
        self._records = [json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.strip()]
        for item in self._records:
            required = ("id", "text", "source_type", "source_locator")
            if not isinstance(item, dict) or any(not isinstance(item.get(key), str) or not item[key] for key in required):
                raise ValueError("record must contain non-empty string id, text, source_type, source_locator")
            if item["source_type"] not in _SUPPORTED_SOURCE_TYPES:
                raise ValueError("unsupported record source_type")
            if not isinstance(item.get("terms"), list) or any(not isinstance(term, str) for term in item["terms"]):
                raise ValueError("record terms must be a list of strings")
            if "purposes" in item and (not isinstance(item["purposes"], list) or
                    any(purpose not in ("local_context", "planner", "research") for purpose in item["purposes"])):
                raise ValueError("record purposes must be a list of supported purposes")
            if item.get("model_scope") is not None and not isinstance(item["model_scope"], str):
                raise ValueError("record model_scope must be a string or null")
        digest = sha256(manifest_bytes + b"\0" + data)
        self._resources = {}
        for name, resource in sorted(self._manifest.get("resources", {}).items()):
            raw = self._read_external(resource["path"])
            digest.update(name.encode("utf-8") + b"\0" + raw)
            value = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(value, (list, dict)):
                raise ValueError("resource must contain a JSON array or object")
            self._resources[name] = value
        self._interview_guide = self._load_external_guide(
            digest, manifest_guide=self._manifest.get("interview_guide"), prefer_manifest=True
        )
        if self._interview_guide:
            self._resources["interview_guide"] = {"text": self._interview_guide}
        self.kb_version = "sha256:" + digest.hexdigest()
        self._index = LexicalIndex(" ".join([*item["terms"], item["text"]]) for item in self._records)

    def _load_external_standard(self, *, manifest_bytes, manifest):
        self._external_mode = "standard"
        self._manifest = manifest
        digest = sha256()
        if manifest_bytes is not None:
            digest.update(b"manifest.json\0" + manifest_bytes)
        data = {}
        for name in _FILES:
            rel = f"knowledge/{name}"
            if (self._root / rel).is_file():
                content = self._read_external(rel)
                digest.update(rel.encode("utf-8") + b"\0" + content)
                data[name] = [json.loads(line) for line in content.decode("utf-8-sig").splitlines() if line.strip()]
            else:
                data[name] = []
        self.sources = {item["id"]: item for item in data[_FILES[0]] if isinstance(item, dict) and item.get("id")}
        self.concepts, self.models, self.hypotheses, self.usage, self.families = (data[name] for name in _FILES[1:])
        self._interview_guide = self._load_external_guide(
            digest, manifest_guide=self._manifest.get("interview_guide"), prefer_manifest=False
        )
        self._resources = {"families": deepcopy(self.families)}
        if (self._root / "asr/normalization_rules.json").is_file():
            content = self._read_external("asr/normalization_rules.json")
            digest.update(b"asr/normalization_rules.json\0" + content)
            self._resources["asr_normalization"] = json.loads(content.decode("utf-8-sig"))
        if (self._root / "asr/hotwords.csv").is_file():
            content = self._read_external("asr/hotwords.csv")
            digest.update(b"asr/hotwords.csv\0" + content)
            self._resources["asr_hotwords"] = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
        if (self._root / "stimuli/manifest.jsonl").is_file():
            content = self._read_external("stimuli/manifest.jsonl")
            digest.update(b"stimuli/manifest.jsonl\0" + content)
            self._resources["visual_index"] = [
                json.loads(line) for line in content.decode("utf-8-sig").splitlines() if line.strip()
            ]
        for name, resource in sorted(self._manifest.get("resources", {}).items()):
            if isinstance(resource, dict) and resource.get("path"):
                raw = self._read_external(resource["path"])
                digest.update(name.encode("utf-8") + b"\0" + raw)
                value = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(value, (list, dict)):
                    raise ValueError("resource must contain a JSON array or object")
                self._resources[name] = value
        if self._interview_guide:
            self._resources["interview_guide"] = {"text": self._interview_guide}
        self.kb_version = "sha256:" + digest.hexdigest()
        self._index = LexicalIndex(
            " ".join([item.get("canonical", ""), *item.get("aliases", []), item.get("definition", "")])
            for item in self.concepts
        )
        self._usage_index = LexicalIndex(
            " ".join([*item.get("terms", []), item.get("text", "")])
            for item in self.usage
        )

    def _read_external(self, relative):
        path = (self._root / relative).resolve()
        if not path.is_relative_to(self._root):
            raise ValueError("knowledge package path escapes its root")
        return path.read_bytes()

    def describe(self):
        if not self._enabled:
            return None
        if self._external_mode == "records":
            resources = {
                name: {k: v for k, v in item.items() if k != "path"}
                for name, item in self._manifest.get("resources", {}).items()
            }
            if self._interview_guide:
                resources.setdefault("interview_guide", {"format": "json"})
            result = {
                key: self._manifest[key]
                for key in ("kb_id", "domain", "description", "language", "name", "topic_aliases")
                if key in self._manifest
            } | {
                "kb_version": self.kb_version,
                "capabilities": ["retrieval"] + (["resources"] if resources else []),
                "resources": resources,
            }
            if self._interview_guide:
                result["interview_guide"] = self._interview_guide
            return result
        if self._external_mode == "standard":
            kb_id = self._manifest.get("kb_id") or self._root.name
            name = self._manifest.get("name") or kb_id
            domain = self._manifest.get("domain") or name
            description = self._manifest.get("description") or f"{domain} 知识库"
            language = self._manifest.get("language") or "zh"
            topic_aliases = self._manifest.get("topic_aliases")
            if not isinstance(topic_aliases, list) or not topic_aliases:
                topic_aliases = list(dict.fromkeys(x for x in (domain, name) if isinstance(x, str) and x))
            manifest_resources = self._manifest.get("resources", {})
            resources = {}
            for rname in self._resources:
                meta = manifest_resources.get(rname) if isinstance(manifest_resources, dict) else None
                resources[rname] = (
                    {k: v for k, v in meta.items() if k != "path"}
                    if isinstance(meta, dict)
                    else {"format": "json"}
                )
            result = {
                "kb_id": kb_id,
                "name": name,
                "domain": domain,
                "description": description,
                "language": language,
                "kb_version": self.kb_version,
                "topic_aliases": topic_aliases,
                "capabilities": ["retrieval"] + (["resources"] if resources else []),
                "resources": resources,
            }
            if self._interview_guide:
                result["interview_guide"] = self._interview_guide
            return result
        resources = {
            "asr_normalization": {"format": "json"},
            "asr_hotwords": {"format": "json"},
            "visual_index": {"format": "json"},
            "families": {"format": "json"},
        }
        if self._interview_guide:
            resources["interview_guide"] = {"format": "json"}
        result = {
            "kb_id": "vortex-example",
            "name": "\u6da1\u65cb\u632f\u8361\u5668\u793a\u4f8b\u77e5\u8bc6\u5e93",
            "domain": "\u6da1\u65cb\u632f\u8361\u5668",
            "description": "\u4ea7\u54c1\u672f\u8bed\u3001\u578b\u53f7\u53ca\u6765\u6e90\u7ebf\u7d22\u793a\u4f8b",
            "language": "zh",
            "kb_version": self.kb_version,
            "topic_aliases": ["涡旋振荡器使用体验", "涡旋振荡器", "vortex mixer"],
            "capabilities": ["retrieval", "resources"],
            "resources": resources,
        }
        if self._interview_guide:
            result["interview_guide"] = self._interview_guide
        return result

    def resource(self, name):
        """Read a declared JSON resource; KeyError means absent."""
        if not self._enabled:
            raise KeyError(name)
        return deepcopy(self._resources[name])

    def asset(self, asset_id):
        """Read a locally available visual asset by its stable index ID."""
        try:
            index = self._resources.get("visual_index", []) if self._enabled else []
            item = next(item for item in index if item.get("id") == asset_id)
            relative = item.get("local_path") or item.get("cache_target")
            if not isinstance(relative, str) or not relative:
                raise KeyError(asset_id)
            if self._external:
                try:
                    data = self._read_external(relative)
                except FileNotFoundError:
                    if (
                        self._external_mode == "standard"
                        and not relative.startswith("stimuli/")
                        and ".." not in Path(relative).parts
                    ):
                        data = self._read_external(f"stimuli/{relative}")
                    else:
                        raise
            else:
                prefix = "stimuli/"
                if not relative.startswith(prefix) or ".." in Path(relative).parts:
                    raise KeyError(asset_id)
                data = files("domain_knowledge.visual_assets").joinpath(relative[len(prefix):]).read_bytes()
        except (KeyError, StopIteration, FileNotFoundError, ValueError):
            raise KeyError(asset_id) from None
        return {"data": data, "media_type": mimetypes.guess_type(relative)[0] or "application/octet-stream",
                "filename": Path(relative).name, "metadata": deepcopy(item)}

    def _record_matches(self, records, index, query, purpose, model_id):
        matches = []
        for item, score in zip(records, index.scores(query)):
            if purpose == "local_context" and item["source_type"] == "MARKET_HYPOTHESIS":
                continue
            if purpose not in item.get("purposes", ["local_context", "planner", "research"]):
                continue
            scope = item.get("model_scope")
            if scope is not None and scope != model_id:
                continue
            found = [term for term in item.get("terms", []) if term and term.casefold() in query]
            if not found and score <= 0:
                continue
            locator = item.get("source_locator") or self._locator(item, "usage.jsonl")
            matches.append(((max(map(len, found), default=0), score), {
                "id": item["id"], "text": item["text"], "source_type": item["source_type"],
                "source_locator": locator, "kb_version": self.kb_version,
                "model_scope": scope}))
        return matches

    def _retrieve_external(self, query, purpose, model_id, limit):
        matches = self._record_matches(self._records, self._index, query, purpose, model_id)
        matches.sort(key=lambda entry: entry[0], reverse=True)
        return [item for _, item in matches[:limit]]

    def _locator(self, item, filename):
        refs = []
        for source_id in item.get("source_ids", []):
            source = self.sources.get(source_id)
            if source:
                refs.append(f'{source_id}: {source.get("url") or source.get("file") or source.get("title", source_id)}')
            else:
                refs.append(source_id)
        suffix = ("; " + "; ".join(refs)) if refs else ""
        return f'knowledge/{filename}#{item["id"]}{suffix}'

    def _result(self, item, text, source_type, filename, model_scope=None):
        return {"id": item["id"], "text": text, "source_type": source_type,
                "source_locator": self._locator(item, filename), "kb_version": self.kb_version,
                "model_scope": model_scope}

    def retrieve(self, query, *, purpose="local_context", model_id=None, limit=3):
        if purpose not in ("local_context", "planner", "research"):
            raise ValueError("purpose must be local_context, planner or research")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            raise ValueError("limit must be a non-negative integer")
        query = query.strip().casefold()
        if not query or not limit:
            return []
        if not self._enabled:
            return []
        if self._external_mode == "records":
            return self._retrieve_external(query, purpose, model_id, limit)
        matches = []
        for item, score in zip(self.concepts, self._index.scores(query)):
            # Report-derived experience labels can themselves suggest unmentioned problems.
            if purpose == "local_context" and item.get("category") == "experience":
                continue
            terms = [item["canonical"], *item.get("aliases", [])]
            found = [term for term in terms if term and term.casefold() in query]
            if found or score > 0:
                term = max(found, key=len) if found else None
                label = f'{term} → {item["canonical"]}' if term else item["canonical"]
                text = f'术语候选：{label}；具体含义需结合受访者表述确认。'
                source_type = item.get("source_type") if item.get("source_type") in ("FIELD_CONTEXT", "INTERVIEW_METHOD") else "FIELD_CONTEXT"
                matches.append(((len(term) if term else 0, score), self._result(item, text, source_type, "concepts.jsonl")))
        if model_id:
            for item in self.models:
                if item.get("id") == model_id and item.get("verification") == "manufacturer_checked":
                    text = f'{item["brand"]} {item["model"]} 规格：' + json.dumps(item["specs"], ensure_ascii=False, separators=(",", ":"))
                    matches.append(((float("inf"), 0), self._result(item, text, "DEVICE_VERIFIED", "models.jsonl", model_id)))
        if purpose in ("planner", "research"):
            for item in self.hypotheses:
                topic = item.get("topic", "")
                if topic and topic.casefold() in query:
                    text = f'未验证的市场研究假设：{topic}。{item.get("evidence_note", "")}'
                    matches.append(((len(topic), 0), self._result(item, text, "MARKET_HYPOTHESIS", _FILES[3])))
        matches.extend(self._record_matches(self.usage, self._usage_index, query, purpose, model_id))
        matches.sort(key=lambda entry: entry[0], reverse=True)
        return [item for _, item in matches[:limit]]
