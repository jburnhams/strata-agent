"""Migrations run on a scratch database and the migrated schema matches the models."""

import datetime
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session
from strata_python.db import migrations as db_migrations
from strata_python.db.testing import test_migrations, test_schema_matches_models  # noqa: F401

from strataagent import db
from strataagent.models import RdEmbedding, RdItem, RdPr


def test_rd_items_migration_retains_sqlite_id_growth(tmp_path: Path) -> None:
    """A copied table must not make an old finding embedding name a new item."""

    engine = sa.create_engine(f"sqlite+pysqlite:///{tmp_path / 'migration-identity.db'}")
    try:
        db_migrations.upgrade(engine, db.PROJECT.migrations_dir, db.PROJECT.metadata)
        db_migrations.downgrade(engine, db.PROJECT.migrations_dir, db.PROJECT.metadata, revision="9479da7370dc")
        db_migrations.upgrade(engine, db.PROJECT.migrations_dir, db.PROJECT.metadata)
        with Session(engine) as session:
            now = datetime.datetime(2026, 12, 20, tzinfo=datetime.UTC)
            pr = RdPr(
                repo="octo/app",
                number=1,
                title="t",
                author="a",
                author_is_bot=False,
                state="OPEN",
                draft=False,
                created=now,
                head_sha="a" * 40,
                base_ref="main",
                additions=1,
                deletions=0,
                changed_files=1,
                commits=1,
                body_chars=0,
                labels_json="[]",
                features_json="{}",
                features_version="f2",
                github_updated=now,
                collected=now,
            )
            session.add(pr)
            session.flush()
            pr_id = pr.id
            for github_id in (1, 2):
                session.add(
                    RdItem(
                        pr_id=pr_id,
                        kind="inline",
                        github_id=github_id,
                        reviewer="bot",
                        reviewer_is_bot=True,
                        created=now,
                        body="finding",
                        commit_sha="a" * 40,
                    )
                )
            session.flush()
            old_id = session.query(RdItem.id).filter(RdItem.github_id == 2).one()[0]
            session.add(
                RdEmbedding(kind="finding", repo="octo/app", number=1, ref=str(old_id), model="m", dim=1, vector=b"x")
            )
            session.query(RdItem).filter(RdItem.id == old_id).delete()
            session.commit()

        with Session(engine) as session:
            ddl = session.scalar(sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name='rd_items'"))
            assert ddl is not None
            assert "AUTOINCREMENT" in ddl.upper()

        # Dropping the column rebuilds the table on SQLite; the allocated-id high-water mark must survive it.
        db_migrations.downgrade(engine, db.PROJECT.migrations_dir, db.PROJECT.metadata, revision="a0515a984e94")
        with engine.begin() as conn:
            cols = [row[1] for row in conn.execute(sa.text("PRAGMA table_info(rd_items)")) if row[1] not in {"id"}]
            listed = ", ".join(c if c != "github_id" else "4" for c in cols)
            conn.execute(
                sa.text(  # noqa: S608 - column names come from the table's own PRAGMA
                    f"INSERT INTO rd_items ({', '.join(cols)}) SELECT {listed} FROM rd_items WHERE github_id = 1"
                )
            )
            after_downgrade = conn.execute(sa.text("SELECT id FROM rd_items WHERE github_id = 4")).scalar_one()
        assert after_downgrade > old_id

        # The upgrade only adds a column and an index, so ids keep growing across it too.
        db_migrations.upgrade(engine, db.PROJECT.migrations_dir, db.PROJECT.metadata)
        with Session(engine) as session:
            ddl = session.scalar(sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name='rd_items'"))
            assert ddl is not None
            assert "AUTOINCREMENT" in ddl.upper()
            newest = RdItem(
                pr_id=pr_id,
                kind="inline",
                github_id=5,
                reviewer="bot",
                reviewer_is_bot=True,
                created=now,
                body="newest",
                commit_sha="a" * 40,
            )
            session.add(newest)
            session.flush()
            assert newest.id > after_downgrade
    finally:
        engine.dispose()
