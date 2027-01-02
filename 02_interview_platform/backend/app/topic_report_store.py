"""Retention and storage for generated topic reports."""
import asyncio
import logging
from base64 import b64encode
from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, ForeignKey, Index, JSON, LargeBinary, String, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from .main import Base, uid

RETENTION = timedelta(days=30)
SWEEP_SECONDS = 3600
REPORT_CONSENT_FIELDS = ("accepted", "third_party_model", "image_upload", "audio_storage")
NO_STORE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
EXPORT_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
logger = logging.getLogger(__name__)


class TopicReport(Base):
    __tablename__ = "topic_reports"
    __table_args__ = (Index("ix_topic_reports_owner_topic_created", "admin_id", "topic", "created_at"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    admin_id: Mapped[str] = mapped_column(String)
    topic: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    document: Mapped[dict] = mapped_column(JSON)


class ReportUsage(Base):
    """One debit per successful report, independent of document retention."""
    __tablename__ = "report_usage"
    __table_args__ = (Index("ix_report_usage_admin_time", "admin_id", "created_at"),)
    report_id: Mapped[str] = mapped_column(String, primary_key=True)
    admin_id: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class TopicReportSource(Base):
    __tablename__ = "topic_report_sources"

    report_id: Mapped[str] = mapped_column(ForeignKey("topic_reports.id", ondelete="CASCADE"), primary_key=True)
    session_id: Mapped[str] = mapped_column(String, primary_key=True, index=True)


class TopicReportAsset(Base):
    __tablename__ = "topic_report_assets"

    report_id: Mapped[str] = mapped_column(ForeignKey("topic_reports.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String, primary_key=True)
    mime: Mapped[str] = mapped_column(String)
    content: Mapped[bytes] = mapped_column(LargeBinary)


def now():
    # Both database dialects store these columns as UTC timestamps without offsets.
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def save(db, admin_id, topic, rendered, *, inline_assets):
    content, figures, downloads = rendered
    report_id, created = uid(), now()
    expires = created + RETENTION
    base = f"/api/admin/topic-analysis/reports/{report_id}"
    document = {
        **content, "schema_version": 1, "report_id": report_id,
        "created_at": created.isoformat() + "Z", "expires_at": expires.isoformat() + "Z",
        "downloads": {key: f"{base}/assets/{key}" for key in downloads},
        "figures": [],
    }
    for ref, source in content["references"].items():
        if "media" in source:
            source["media"]["url"] = f"{base}/media/{ref}"
    assets = []
    for index, figure in enumerate(figures):
        key = f"figure-{index}"
        assets.append(TopicReportAsset(report_id=report_id, key=key, mime=figure["mime"], content=figure["data"]))
        document["figures"].append({**{k: v for k, v in figure.items() if k != "data"},
                                    "asset_url": f"{base}/assets/{key}"})
    for key, data in downloads.items():
        assets.append(TopicReportAsset(report_id=report_id, key=key, mime=EXPORT_TYPES[key], content=data))
    db.add(ReportUsage(report_id=report_id, admin_id=admin_id, created_at=created))
    db.add(TopicReport(id=report_id, admin_id=admin_id, topic=topic, created_at=created,
                       expires_at=expires, document=document))
    await db.flush()
    db.add_all(assets)
    db.add_all(TopicReportSource(report_id=report_id, session_id=item["session_id"]) for item in content["sample"])
    if inline_assets:
        return {**document,
                "figures": [{**meta, "data": b64encode(figure["data"]).decode("ascii")}
                            for meta, figure in zip(document["figures"], figures)],
                "downloads": {key: b64encode(data).decode("ascii") for key, data in downloads.items()}}
    return document


async def delete_reports(db, *conditions):
    await db.execute(delete(TopicReport).where(*conditions))


async def forget_sources(db, session_ids):
    report_ids = select(TopicReportSource.report_id).where(TopicReportSource.session_id.in_(session_ids))
    await delete_reports(db, TopicReport.id.in_(report_ids))


async def purge_expired(session):
    async with session() as db:
        await delete_reports(db, TopicReport.expires_at <= now())
        await db.commit()


async def cleanup_loop(session):
    while True:
        try:
            await purge_expired(session)
        except Exception:
            logger.exception("Expired topic report cleanup failed")
        await asyncio.sleep(SWEEP_SECONDS)
