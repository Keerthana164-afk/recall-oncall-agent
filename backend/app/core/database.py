from collections.abc import Generator
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from app.core.config import settings


class UTCDateTime(TypeDecorator[datetime]):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Any
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(
        self, value: datetime | None, dialect: Any
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


def create_database_engine(database_url: str | None = None) -> Engine:
    url = database_url or settings.database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine_options: dict[str, Any] = {}
    if url in {"sqlite://", "sqlite:///:memory:"}:
        engine_options["poolclass"] = StaticPool

    database_engine = create_engine(url, connect_args=connect_args, **engine_options)

    if url.startswith("sqlite"):
        @event.listens_for(database_engine, "connect")
        def enable_sqlite_foreign_keys(
            connection: Any, connection_record: Any
        ) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return database_engine


engine = create_database_engine()
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def init_db(database_engine: Engine = engine) -> None:
    from app.models import incident  # noqa: F401

    Base.metadata.create_all(bind=database_engine)
    if database_engine.dialect.name == "sqlite":
        additive_columns = {
            "investigations": {
                "result_data": "JSON",
                "triggered_by_fix_attempt_id": "CHAR(32)",
            },
            "engineer_feedback": {
                "time_to_resolve_minutes": "INTEGER",
            },
            "incidents": {
                "deployment_id": "VARCHAR(200)",
                "deployment_context": "TEXT",
            },
        }
        with database_engine.connect() as connection:
            existing_columns = {
                table: {
                    column["name"]
                    for column in database_engine.dialect.get_columns(
                        connection, table
                    )
                }
                for table in additive_columns
            }
        with database_engine.begin() as connection:
            for table, columns in additive_columns.items():
                for column, column_type in columns.items():
                    if column not in existing_columns[table]:
                        connection.exec_driver_sql(
                            f"ALTER TABLE {table} ADD COLUMN {column} {column_type}"
                        )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "ix_investigations_triggered_by_fix_attempt_id "
                "ON investigations (triggered_by_fix_attempt_id)"
            )
    if database_engine.dialect.name == "sqlite":
        with database_engine.begin() as connection:
            for table in ("fix_attempts", "engineer_feedback"):
                for operation in ("UPDATE", "DELETE"):
                    trigger = f"prevent_{table}_{operation.lower()}"
                    connection.exec_driver_sql(
                        f"""
                        CREATE TRIGGER IF NOT EXISTS {trigger}
                        BEFORE {operation} ON {table}
                        BEGIN
                            SELECT RAISE(ABORT, '{table} records are immutable');
                        END
                        """
                    )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
