"""Compare transferred resources with the recipient's existing configuration."""
import asyncio
import json
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path

from sqlalchemy import select

from .account_resources import configured_topics, copy_topic, interview_resources, owned_knowledge
from .admin import InterviewTopic, KnowledgeBase
from .main import app


def package_digest(path):
    root = Path(path)
    if not root.is_dir():
        return None
    digest = sha256()
    has_files = False
    try:
        for item in sorted(root.rglob("*")):
            if item.is_file():
                has_files = True
                digest.update(item.relative_to(root).as_posix().encode() + b"\0")
                with item.open("rb") as stream:
                    digest.update(file_digest(stream, "sha256").digest())
    except OSError:
        return None
    return digest.hexdigest() if has_files else None


@dataclass(frozen=True)
class MergeTarget:
    topic_id: str | None
    kb_id: str | None


async def preview_merges(db, transfer, participants, interviews):
    account_id = transfer.target_admin_id
    topics = {topic.title: topic for topic in await db.scalars(
        select(InterviewTopic).where(InterviewTopic.admin_id == account_id)
    )}
    libraries = list(await db.scalars(select(KnowledgeBase).where(
        KnowledgeBase.owner_id == account_id,
    ).order_by(KnowledgeBase.created_at, KnowledgeBase.id)))
    digests = {}
    matches = {}
    evidence = {}
    topic_names = {}
    kb_names = {}

    async def fingerprint(kb, file_path="", guide=None):
        lineage = kb.source_kb_id or kb.id
        path = file_path or (kb.file_path if kb.owner_id != "system" else "")
        if path:
            if path not in digests:
                digests[path] = await asyncio.to_thread(package_digest, path)
            if digests[path] is None:
                return None
            content = ("package", digests[path])
        elif lineage in {"vortex", "builtin"}:
            content = ("system", lineage)
        else:
            return None
        return (kb.name, kb.domain or "", kb.description or "",
                guide if guide is not None else (kb.interview_guide or ""),
                kb.suggested_topic_title or "", content)

    async def compare(key, title, description, kb_id, *, binding=None, guide=None):
        local_topic = topics.get(title)
        local_kb = None
        proof = None
        if kb_id != "none":
            source = await db.get(KnowledgeBase, kb_id)
            if source:
                proof = await fingerprint(source, (binding or {}).get("file_path", ""), guide)
                if proof is not None:
                    for kb in libraries:
                        if kb.name != source.name or await fingerprint(kb) != proof:
                            continue
                        if binding and binding.get("status") == "bound":
                            candidate_binding = {**binding, "admin_kb_id": kb.id, "file_path": kb.file_path}
                            if app.state.knowledge_catalog.for_study({"knowledge_binding": candidate_binding}) is None:
                                continue
                        local_kb = local_kb or kb
                        if local_topic and local_topic.knowledge_base_id == kb.id:
                            local_kb = kb
                            break
        topic_match = (local_topic and (local_topic.description or "") == description and (
            (kb_id == "none" and (local_topic.knowledge_base_id or "none") == "none")
            or (local_kb and local_topic.knowledge_base_id == local_kb.id)
        ))
        if topic_match:
            topic_names[local_topic.id] = local_topic.title
        if local_kb:
            kb_names[local_kb.id] = local_kb.name
        if topic_match or local_kb:
            match = MergeTarget(local_topic.id if topic_match else None, local_kb.id if local_kb else None)
            matches[key] = match
            evidence[key] = (match.topic_id, match.kb_id, title, description, proof)

    covered = {p.id: set() for p in participants}
    by_session = {p.used_session_id: p.id for p in participants if p.used_session_id}
    interview_inputs = {}
    for interview in interviews:
        study = interview.study or {}
        resources = await interview_resources(db, study)
        interview_inputs[interview.id] = resources
        title, description, kb_id, topic, binding = resources
        participant_id = study.get("participant_id") or by_session.get(interview.id)
        if participant_id in covered:
            covered[participant_id].add(topic.title if topic else title)
        await compare(interview.id, title, description, kb_id, binding=binding, guide=study.get("interview_guide"))
    checked = set()
    for participant in participants:
        for topic in await configured_topics(db, participant, covered[participant.id]):
            if topic.id not in checked:
                await compare(topic.id, topic.title, topic.description or "", topic.knowledge_base_id or "none")
                checked.add(topic.id)

    token = sha256(json.dumps([transfer.id, evidence], sort_keys=True).encode()).hexdigest() if matches else None
    preview = {
        "merge_token": token,
        "topics": [{"id": item_id, "name": name} for item_id, name in topic_names.items()],
        "knowledge_bases": [{"id": item_id, "name": name} for item_id, name in kb_names.items()],
    }
    return preview, matches, interview_inputs


class TransferCopies:
    def __init__(
        self,
        db,
        account_id,
        matches,
        *,
        topic_mode: str = "copy",
        assigned_topics: dict | None = None,
    ):
        self.db = db
        self.account_id = account_id
        self.matches = matches
        self.topic_mode = topic_mode or "copy"
        self.assigned_topics = assigned_topics or {}
        self.knowledge = {}
        self.topics = {}

    def _assigned_topic(self, source, title):
        if source and source.id in self.assigned_topics:
            return self.assigned_topics[source.id]
        if title and title in self.assigned_topics:
            return self.assigned_topics[title]
        return self.assigned_topics.get("*")

    def assign_existing_used(self, key, source, title) -> bool:
        return self._assigned_topic(source, title) is not None

    async def resolve(self, key, title, description, kb_id, source, path="", guide=None):
        assigned = self._assigned_topic(source, title)
        if assigned is not None:
            return assigned, assigned.knowledge_base_id or "none"

        match = self.matches.get(key)
        target_kb = match.kb_id if match else None
        if not target_kb:
            source_kb = await self.db.get(KnowledgeBase, kb_id) if kb_id != "none" else None
            current_path = source_kb.file_path if source_kb and source_kb.owner_id != "system" else ""
            current_guide = source_kb.interview_guide if source_kb else ""
            kb_key = (kb_id, path or current_path, guide if guide is not None else current_guide)
            if kb_key not in self.knowledge:
                self.knowledge[kb_key] = await owned_knowledge(
                    self.db,
                    self.account_id,
                    kb_id,
                    allow_private=True,
                    file_path=path,
                    guide=guide,
                    reuse=True,
                )
            target_kb = self.knowledge[kb_key]

        if match and match.topic_id and self.topic_mode == "copy":
            return await self.db.get(InterviewTopic, match.topic_id), target_kb

        topic_key = (
            self.topic_mode,
            source.id if source else None,
            title,
            description,
            target_kb,
        )
        if topic_key not in self.topics:
            self.topics[topic_key] = await copy_topic(
                self.db,
                self.account_id,
                title,
                description,
                target_kb,
                source,
                reuse=False,
                reuse_by_version=(self.topic_mode == "copy"),
                sync_mode=(self.topic_mode == "sync"),
            )
        return self.topics[topic_key], target_kb
