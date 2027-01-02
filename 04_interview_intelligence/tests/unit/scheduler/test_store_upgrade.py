import asyncio
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from interview_intelligence.scheduler.store import upgrade_task_type


def test_upgrade_legacy_tasks_preserves_data_and_is_idempotent(tmp_path):
    async def exercise():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}")
        async with engine.begin() as connection:
            await connection.execute(text(
                "CREATE TABLE intelligence_tasks (id VARCHAR PRIMARY KEY, status VARCHAR NOT NULL)"
            ))
            await connection.execute(text(
                "CREATE TABLE intelligence_strategies (session_id VARCHAR PRIMARY KEY, body JSON NOT NULL)"
            ))
            await connection.execute(text("INSERT INTO intelligence_tasks VALUES ('task-1', 'queued')"))
            await connection.execute(text("INSERT INTO intelligence_strategies VALUES ('session-1', '{\"topic\":\"work\"}')"))
            await upgrade_task_type(connection)
            await upgrade_task_type(connection)
            task = (await connection.execute(text(
                "SELECT id, status, task_type FROM intelligence_tasks"
            ))).one()
            strategy = (await connection.execute(text(
                "SELECT session_id, body FROM intelligence_strategies"
            ))).one()
            assert tuple(task) == ("task-1", "queued", "global_planner")
            assert tuple(strategy) == ("session-1", '{"topic":"work"}')
        await engine.dispose()

    asyncio.run(exercise())


def test_scheduler_initializes_with_real_pre_curator_schema(tmp_path):
    from interview_intelligence.scheduler import TaskScheduler
    from interview_intelligence.scheduler.store import PlannerTask, PublishedStrategy
    from sqlalchemy import MetaData

    async def exercise():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'old-host.db'}")
        old = MetaData()
        table = PlannerTask.__table__.to_metadata(old)
        table._columns.remove(table.c.task_type)
        PublishedStrategy.__table__.to_metadata(old)
        async with engine.begin() as connection:
            await connection.run_sync(old.create_all)
            await connection.execute(text(
                "INSERT INTO intelligence_tasks "
                "(id, session_id, through_event_seq, reason, status, attempts, run_metadata, updated_at) "
                "VALUES ('old-task', 'session', 4, 'four_completed_turns', 'running', 2, '{}', 'old')"))
            await connection.execute(text(
                "INSERT INTO intelligence_strategies VALUES ('session', 'old-task', '{}', 'old')"))
        reader = SimpleNamespace(session_factory=async_sessionmaker(engine, expire_on_commit=False))
        scheduler = TaskScheduler(reader, authorization_for_session=lambda sid: "synthetic")
        try:
            await scheduler.initialize(engine)
            await scheduler.initialize(engine)
            async with reader.session_factory() as db:
                task = await db.get(PlannerTask, "old-task")
                assert (task.task_type, task.status, task.attempts) == ("global_planner", "failed", 2)
                assert (await db.get(PublishedStrategy, "session")).body == {}
        finally:
            await scheduler.close()
            await engine.dispose()

    asyncio.run(exercise())
