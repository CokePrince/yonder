"""Account ownership and historical links for interview topics and knowledge."""
import asyncio
import json
import shutil
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import or_, select

from .admin import InterviewTopic, KB_STORAGE_DIR, KnowledgeBase, Participant, utc
from .main import Interview, Session, STUDY, locks, uid


async def _kb_lineage(db, kb_id: str | None) -> str:
    if not kb_id or kb_id == "none":
        return "none"
    kb = await db.get(KnowledgeBase, kb_id)
    if not kb:
        return kb_id
    return kb.source_kb_id or kb.id


async def compute_topic_content_hash(
    db,
    title: str,
    description: str,
    kb_id: str | None,
    component_settings: dict | None = None,
) -> str:
    """Compute canonical SHA-256 fingerprint of a topic's substantive content.

    Only persisted substantive fields (title, description, KB lineage, component_settings)
    contribute to the hash. Discarded drafts, metadata touches, or active-toggle edits
    do not alter this fingerprint; reverting an edit restores the exact previous hash.
    """
    kb_key = await _kb_lineage(db, kb_id)
    normalized_components = component_settings or {}
    payload = json.dumps(
        {
            "title": (title or "").strip(),
            "description": (description or "").strip(),
            "kb_lineage": kb_key,
            "component_settings": normalized_components,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256(payload.encode("utf-8")).hexdigest()


async def stamp_topic_version(db, topic: InterviewTopic, *, is_new: bool = False) -> bool:
    """Update topic.content_hash and increment version only when content actually changes.

    Returns True if content_hash changed.
    """
    new_hash = await compute_topic_content_hash(
        db,
        topic.title,
        topic.description or "",
        topic.knowledge_base_id,
        topic.component_settings,
    )
    if is_new or not (topic.content_hash or "").strip():
        topic.content_hash = new_hash
        topic.version = max(1, int(topic.version or 1))
        return True
    if topic.content_hash != new_hash:
        topic.content_hash = new_hash
        topic.version = int(topic.version or 1) + 1
        return True
    return False


async def sync_topic_group(db, source_topic: InterviewTopic) -> int:
    """Propagate substantive edits bi-directionally to all peer topics in the same sync_group_id."""
    if not source_topic.sync_group_id:
        return 0
    peers = list(await db.scalars(select(InterviewTopic).where(
        InterviewTopic.sync_group_id == source_topic.sync_group_id,
        InterviewTopic.id != source_topic.id,
    )))
    if not peers:
        return 0
    updated = 0
    for peer in peers:
        if peer.title != source_topic.title:
            conflict = await db.scalar(select(InterviewTopic.id).where(
                InterviewTopic.admin_id == peer.admin_id,
                InterviewTopic.title == source_topic.title,
                InterviewTopic.id != peer.id,
            ).limit(1))
            if not conflict:
                peer.title = source_topic.title
        peer.description = source_topic.description or ""
        peer.component_settings = dict(source_topic.component_settings) if source_topic.component_settings is not None else None
        if peer.admin_id and source_topic.knowledge_base_id:
            peer.knowledge_base_id = await owned_knowledge(
                db, peer.admin_id, source_topic.knowledge_base_id, allow_private=True, reuse=True,
            )
        peer.content_hash = source_topic.content_hash
        peer.version = max(int(peer.version or 1), int(source_topic.version or 1))
        peer.updated_at = utc()
        updated += 1
    return updated


DEFAULT_TOPICS = {"涡旋振荡器使用体验": "vortex", "实验室设备使用体验": "none"}
DEFAULT_PURPOSES = {
    "涡旋振荡器使用体验": "了解实验室操作人员使用涡旋振荡器的真实流程、痛点与交互习惯",
    "实验室设备使用体验": "探索实验室内常见基础设备的综合使用体验及工作流瓶颈",
}


@asynccontextmanager
async def resource_transaction():
    async with locks.setdefault("account_resources", asyncio.Lock()), Session() as db:
        try:
            yield db
        except Exception:
            for path in reversed(db.info.get("copied_packages", [])):
                shutil.rmtree(path, ignore_errors=True)
            raise


async def copy_package(db, source, destination):
    source = Path(source)
    if not source.is_dir():
        return ""
    if not destination.is_dir():
        db.info.setdefault("copied_packages", []).append(destination)
        await asyncio.to_thread(shutil.copytree, source, destination)
    return str(destination.resolve())


async def owned_knowledge(db, account_id, kb_id, *, allow_private=False, file_path="", guide=None, reuse=True):
    if not kb_id or kb_id == "none":
        return "none"
    source = await db.get(KnowledgeBase, kb_id)
    if source and source.owner_id == account_id:
        return source.id
    if not allow_private and (not source or not source.is_shared):
        raise HTTPException(403, "该账号无权使用此知识库")
    lineage = (source.source_kb_id if source else None) or kb_id
    existing = await db.scalar(select(KnowledgeBase).where(
        KnowledgeBase.owner_id == account_id,
        or_(KnowledgeBase.id == lineage, KnowledgeBase.source_kb_id == lineage),
    ).order_by(KnowledgeBase.created_at, KnowledgeBase.id).limit(1)) if reuse else None
    if existing:
        return existing.id

    copy_id = f"kb_{uid()}"
    package = file_path or (source.file_path if source and source.owner_id != "system" else "")
    copied_path = await copy_package(db, package, KB_STORAGE_DIR / copy_id) if package else ""
    db.add(KnowledgeBase(
        id=copy_id, owner_id=account_id, source_kb_id=lineage, is_shared=False,
        name=source.name if source else kb_id,
        domain=source.domain if source else "",
        description=source.description if source else "",
        interview_guide=guide if guide is not None else (source.interview_guide if source else ""),
        suggested_topic_title=source.suggested_topic_title if source else "",
        file_path=copied_path,
    ))
    await db.flush()
    return copy_id


async def pin_package(db, binding, kb_id):
    path = binding.get("file_path")
    if not path:
        return ""
    version = sha256(str(binding.get("kb_version", "")).encode()).hexdigest()
    destination = KB_STORAGE_DIR / "versions" / kb_id / version
    await copy_package(db, path, destination)
    return str(destination.resolve())


def participant_interviews(participants):
    codes = [p.id for p in participants]
    last_sessions = [p.used_session_id for p in participants if p.used_session_id]
    return select(Interview).where(or_(
        Interview.study["participant_id"].as_string().in_(codes),
        Interview.id.in_(last_sessions),
    )).order_by(Interview.created_at, Interview.id)


async def participant_topics(db, participant):
    topics = list(await db.scalars(select(InterviewTopic).where(
        InterviewTopic.admin_id == participant.admin_id,
    ).order_by(InterviewTopic.created_at, InterviewTopic.id)))
    local = {topic.title: topic for topic in topics}
    by_id = {topic.id: topic for topic in topics}
    active = [topic.title for topic in topics if topic.is_active]
    configured = active or list(DEFAULT_TOPICS)
    if participant.allowed_topic_mode == "custom":
        configured = [title for title in (participant.allowed_topics or []) if title in local or title in DEFAULT_TOPICS]
    elif participant.default_topic in local:
        configured = list(dict.fromkeys([*configured, participant.default_topic]))
    allowed = dict.fromkeys(configured)
    for interview in await db.scalars(participant_interviews([participant])):
        study = interview.study or {}
        topic = by_id.get(study.get("topic_id"))
        if topic:
            allowed[topic.title] = topic
    return {title: topic or local.get(title) for title, topic in allowed.items()}


async def copy_topic(
    db,
    account_id,
    title,
    description,
    kb_id,
    source,
    *,
    reuse=True,
    reuse_by_version=False,
    sync_mode=False,
    component_settings=None,
):
    if source and source.admin_id == account_id:
        return source
    lineage = (source.source_topic_id or source.id) if source else None
    src_components = (
        component_settings
        if component_settings is not None
        else (dict(source.component_settings) if source and source.component_settings is not None else None)
    )
    src_hash = (
        (source.content_hash if source and source.content_hash else None)
        or await compute_topic_content_hash(db, title, description, kb_id, src_components)
    )
    if source and not source.content_hash:
        source.content_hash = src_hash
        source.version = max(1, int(source.version or 1))
    src_version = int(source.version or 1) if source else 1

    topics = list(await db.scalars(select(InterviewTopic).where(InterviewTopic.admin_id == account_id)))

    # 1. Sync mode: share a sync_group_id between source and recipient
    if sync_mode and source is not None:
        if not source.sync_group_id:
            source.sync_group_id = uid()
        for topic in topics:
            if topic.sync_group_id == source.sync_group_id:
                return topic

    # 2. Version-aware reuse: if source hasn't changed since last transfer to this recipient, reuse existing copy
    if (reuse or reuse_by_version) and not sync_mode:
        for topic in topics:
            if lineage and (topic.source_topic_id or topic.id) == lineage:
                if reuse_by_version:
                    # Exact version/content match against source snapshot
                    if topic.source_content_hash == src_hash:
                        return topic
                    # Legacy copy created before versioning: match by live content hash
                    if not topic.source_content_hash:
                        topic_hash = topic.content_hash or await compute_topic_content_hash(
                            db, topic.title, topic.description or "", topic.knowledge_base_id, topic.component_settings
                        )
                        if topic_hash == src_hash:
                            topic.source_content_hash = src_hash
                            topic.source_topic_version = src_version
                            return topic
                elif topic.knowledge_base_id == kb_id:
                    return topic
            elif reuse and not lineage and topic.knowledge_base_id == kb_id:
                if (topic.title == title and topic.source_topic_id is None
                        and (topic.description or "") == description):
                    return topic

    names = {topic.title for topic in topics}
    copied_title = title
    suffix = 1
    while copied_title in names:
        label = "（转入）" if suffix == 1 else f"（转入 {suffix}）"
        copied_title = title[:200 - len(label)] + label
        suffix += 1
    topic = InterviewTopic(
        id=uid(),
        admin_id=account_id,
        title=copied_title,
        description=description,
        knowledge_base_id=kb_id,
        source_topic_id=lineage,
        version=src_version if sync_mode else 1,
        content_hash=await compute_topic_content_hash(db, copied_title, description, kb_id, src_components),
        source_topic_version=src_version if source else None,
        source_content_hash=src_hash if source else None,
        sync_group_id=source.sync_group_id if (sync_mode and source) else None,
        component_settings=src_components,
        is_active=False,
    )
    db.add(topic)
    await db.flush()
    return topic


async def configured_topics(db, participant, covered_titles):
    configured = participant.allowed_topics or [] if participant.allowed_topic_mode == "custom" else []
    names = set(configured)
    if participant.default_topic:
        names.add(participant.default_topic)
    remaining = names - covered_titles
    return list(await db.scalars(select(InterviewTopic).where(
        InterviewTopic.admin_id == participant.admin_id,
        InterviewTopic.title.in_(remaining),
    ).order_by(InterviewTopic.id))) if remaining else []


async def transfer_topic_preferences(db, participant, copies, copied_titles):
    configured = participant.allowed_topics or [] if participant.allowed_topic_mode == "custom" else []
    sources = await configured_topics(db, participant, copied_titles.keys())
    for source in sources:
        topic, _ = await copies.resolve(source.id, source.title, source.description or "", source.knowledge_base_id, source)
        copied_titles[source.title] = topic.title
    if configured:
        participant.allowed_topics = list(dict.fromkeys(
            copied_titles.get(title, title) for title in configured if title in copied_titles or title in DEFAULT_TOPICS
        ))
    if participant.default_topic:
        title = participant.default_topic
        participant.default_topic = copied_titles.get(title) or (title if title in DEFAULT_TOPICS else "")


async def interview_resources(db, study):
    title = study.get("title") or "未命名主题"
    binding = dict(study.get("knowledge_binding") or {})
    source_kb = (
        study.get("topic_kb_id") or binding.get("admin_kb_id")
        or ("vortex" if binding.get("kb_id") == "vortex-example" else binding.get("kb_id"))
        or "none"
    )
    source_topic = await db.get(InterviewTopic, study["topic_id"]) if study.get("topic_id") else None
    if not source_topic:
        source_topic = await db.scalar(select(InterviewTopic).where(
            InterviewTopic.title == title, InterviewTopic.knowledge_base_id == source_kb,
            InterviewTopic.admin_id == study.get("admin_id"),
        ).limit(1))
    description = study.get("topic_description")
    if description is None:
        description = study.get("purpose") or ""
        if source_topic and not source_topic.description and description == STUDY["purpose"]:
            description = ""
    return title, description, source_kb, source_topic, binding


async def link_interview_resources(db, interview, account_id, *, copies=None, resources=None):
    study = dict(interview.study or {})
    title, description, source_kb, source_topic, binding = resources or await interview_resources(db, study)
    path = binding.get("file_path", "")
    guide = study.get("interview_guide")
    if copies is None:
        kb_id = await owned_knowledge(db, account_id, source_kb, allow_private=True, file_path=path, guide=guide)
        topic = await copy_topic(db, account_id, title, description, kb_id, source_topic)
    else:
        topic, kb_id = await copies.resolve(interview.id, title, description, source_kb, source_topic, path, guide)
    if binding.get("status") == "bound" and kb_id != "none" and kb_id != source_kb:
        binding["admin_kb_id"] = kb_id
        if binding.get("file_path"):
            match = copies.matches.get(interview.id) if copies else None
            merged_kb = await db.get(KnowledgeBase, kb_id) if match and match.kb_id else None
            binding["file_path"] = merged_kb.file_path if merged_kb else await pin_package(db, binding, kb_id)
        study["knowledge_binding"] = binding
    effective_title = topic.title if (copies and copies.assign_existing_used(interview.id, source_topic, title)) else study.get("title") or title
    study.update(title=effective_title, topic_id=topic.id, topic_description=description, topic_kb_id=kb_id, admin_id=account_id)
    interview.study = study
    return topic


async def backfill_account_resources():
    async with resource_transaction() as db:
        participants = list(await db.scalars(select(Participant)))
        by_code = {participant.id: participant for participant in participants}
        by_session = {p.used_session_id: p for p in participants if p.used_session_id}
        interviews = await db.scalars(select(Interview).where(or_(
            Interview.study["topic_id"].as_string().is_(None),
            Interview.study["topic_kb_id"].as_string().is_(None),
        )).order_by(Interview.created_at, Interview.id))
        for interview in interviews:
            study = dict(interview.study or {})
            participant = by_code.get(study.get("participant_id")) or by_session.get(interview.id)
            account_id = study.get("admin_id") or (participant.admin_id if participant else None)
            if account_id:
                if participant:
                    study.setdefault("participant_id", participant.id)
                    interview.study = study
                await link_interview_resources(db, interview, account_id)
        topics = await db.scalars(select(InterviewTopic).where(InterviewTopic.knowledge_base_id != "none"))
        for topic in topics:
            if topic.admin_id:
                topic.knowledge_base_id = await owned_knowledge(
                    db, topic.admin_id, topic.knowledge_base_id, allow_private=True,
                )
        await db.commit()
