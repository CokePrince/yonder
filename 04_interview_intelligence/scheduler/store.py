"""05 derived strategy/task ownership in the host database, never an L0 writer."""
from datetime import datetime, timezone

from sqlalchemy import Integer, JSON, String, delete, inspect, text, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now():
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


async def upgrade_task_type(connection):
    """Add the task discriminator to a pre-curator host table, if present."""
    def upgrade(sync_connection):
        inspector = inspect(sync_connection)
        if not inspector.has_table("intelligence_tasks"):
            return
        if any(column["name"] == "task_type" for column in inspector.get_columns("intelligence_tasks")):
            return
        sync_connection.execute(text(
            "ALTER TABLE intelligence_tasks ADD COLUMN task_type VARCHAR "
            "NOT NULL DEFAULT 'global_planner'"
        ))

    await connection.run_sync(upgrade)


class PlannerTask(Base):
    __tablename__ = "intelligence_tasks"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    task_type: Mapped[str] = mapped_column(String, default="global_planner", server_default="global_planner")
    through_event_seq: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    run_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[str] = mapped_column(String)


class PublishedStrategy(Base):
    __tablename__ = "intelligence_strategies"
    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String)
    body: Mapped[dict] = mapped_column(JSON)
    published_at: Mapped[str] = mapped_column(String)


class PublishedCurator(Base):
    __tablename__ = "intelligence_curations"
    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String)
    body: Mapped[dict] = mapped_column(JSON)
    published_at: Mapped[str] = mapped_column(String)


class CuratorPublication(Base):
    __tablename__ = "intelligence_curation_history"
    task_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    body: Mapped[dict] = mapped_column(JSON)
    published_at: Mapped[str] = mapped_column(String)


IntelligenceTask = PlannerTask
PublishedCuration = PublishedCurator


class StrategyStore:
    async def candidate(self, db, session_id, *, knowledge_identity=None):
        row = await db.get(PublishedStrategy, session_id)
        if not row:
            return None
        if knowledge_identity is not None:
            task = await db.get(PlannerTask, row.task_id)
            if not task or task.run_metadata.get("knowledge_identity") != knowledge_identity:
                return None
        return row.body

    async def curator_candidate(self, db, session_id):
        row = await db.get(PublishedCurator, session_id)
        if not row:
            return None
        return row.body

    async def curator_history(self, db, session_id):
        rows = (await db.scalars(select(CuratorPublication).where(
            CuratorPublication.session_id == session_id).order_by(CuratorPublication.published_at, CuratorPublication.task_id))).all()
        current = await db.get(PublishedCurator, session_id)
        bodies = [row.body for row in rows]
        if current and not any(row.task_id == current.task_id for row in rows):
            bodies.append(current.body)
        return bodies

    async def delete_session(self, db, session_id):
        await db.execute(delete(CuratorPublication).where(CuratorPublication.session_id == session_id))
        await db.execute(delete(PublishedStrategy).where(PublishedStrategy.session_id == session_id))
        await db.execute(delete(PublishedCurator).where(PublishedCurator.session_id == session_id))
        await db.execute(delete(PlannerTask).where(PlannerTask.session_id == session_id))
