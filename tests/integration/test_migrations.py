from alembic import command
from sqlalchemy import Engine, inspect, text

from app.db.models import Base
from tests.integration.conftest import alembic_config, temporary_database


def _checks_and_indexes(engine: Engine) -> set[tuple[str, str]]:
    sql = text(
        """
        SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
        WHERE connamespace = 'public'::regnamespace AND conrelid <> 0
          AND conrelid <> COALESCE(to_regclass('alembic_version'), 0)
        UNION ALL
        SELECT indexname, indexdef FROM pg_indexes
        WHERE schemaname = 'public' AND tablename <> 'alembic_version'
        """
    )
    with engine.connect() as connection:
        return {(name, definition) for name, definition in connection.execute(sql)}


def test_up_down_up() -> None:
    with temporary_database() as engine:
        config = alembic_config(engine)

        command.upgrade(config, "head")
        assert set(inspect(engine).get_table_names()) == {*Base.metadata.tables, "alembic_version"}

        command.downgrade(config, "base")
        assert inspect(engine).get_table_names() == ["alembic_version"]
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT count(*) FROM pg_type WHERE typname = 'vector'"))
                == 0
            )

        command.upgrade(config, "head")
        assert set(inspect(engine).get_table_names()) == {*Base.metadata.tables, "alembic_version"}


def test_models_match_migrations(migrated: Engine) -> None:
    command.check(alembic_config(migrated))  # tables, columns, types; raises on a difference

    # Alembic does not compare CHECK constraints, so compare what Postgres itself stored.
    with temporary_database() as from_models:
        with from_models.begin() as connection:
            connection.execute(text("CREATE EXTENSION vector"))
        Base.metadata.create_all(from_models)
        assert _checks_and_indexes(from_models) == _checks_and_indexes(migrated)
