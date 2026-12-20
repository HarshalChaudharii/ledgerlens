"""Alembic migrations against a throwaway PostgreSQL database (`pnpm run check:db`)."""

import pytest
from alembic import command
from sqlalchemy import Engine, text

from tests.db.pg import alembic_config, migrate

pytestmark = pytest.mark.postgres

DOMAIN_TABLES = {
    "contract_version",
    "contract_chunk",
    "supplier",
    "purchase_order",
    "po_line",
    "po_authorization",
    "goods_receipt",
    "grn_line",
    "invoice",
    "invoice_line",
    "exception",
    "match_outcome",
    "workspace",  # M7.1 (0005, 0006)
    "document",
    "job",
    "extraction",
}


def _extensions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.scalars(text("SELECT extname FROM pg_extension")))


def _tables(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        query = text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        return set(connection.scalars(query))


def test_upgrade_enables_pgvector_and_downgrade_keeps_it(empty_engine: Engine) -> None:
    assert "vector" not in _extensions(empty_engine)
    with empty_engine.begin() as connection:
        migrate(connection)
    assert "vector" in _extensions(empty_engine)
    with empty_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
    assert _tables(empty_engine) == DOMAIN_TABLES | {"alembic_version"}
    with empty_engine.begin() as connection:
        command.downgrade(alembic_config(connection), "base")
    assert _tables(empty_engine) == {"alembic_version"}  # every domain table is dropped
    # Alembic does not own pgvector (it may come from the Docker init script): ADR-0008.
    assert "vector" in _extensions(empty_engine)
    with empty_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM alembic_version")) == 0


def test_downgrade_keeps_an_extension_provisioned_before_alembic(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION vector"))  # as the Docker init script does
        migrate(connection)
        command.downgrade(alembic_config(connection), "base")
    assert "vector" in _extensions(empty_engine)


def test_upgrade_is_idempotent_when_the_extension_already_exists(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION vector"))  # as the Docker init script does
        migrate(connection)
    assert "vector" in _extensions(empty_engine)


def test_0003_backfills_the_printed_supplier_of_existing_invoices(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        migrate(connection, "0002")
        connection.execute(text("INSERT INTO supplier (id, name, tax_id) VALUES (1, 'Acme', 'T1')"))
        connection.execute(
            text(
                "INSERT INTO invoice (invoice_number, supplier_id, po_ref, invoice_date, subtotal,"
                " tax_total, total, source_document_id, disposition, ingest_seq) VALUES"
                " ('INV-1', 1, 'PO-1', '2026-01-05', 1.00, 0.18, 1.18, 'doc-1', 'approved', 1)"
            )
        )
        migrate(connection)
        row = connection.execute(
            text("SELECT supplier_name, supplier_tax_id, supplier_id FROM invoice")
        ).one()
    assert tuple(row) == ("Acme", "T1", 1)


def test_0005_moves_existing_rows_into_one_legacy_workspace(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        migrate(connection, "0004")
        connection.execute(text("INSERT INTO supplier (id, name, tax_id) VALUES (1, 'Acme', 'T1')"))
        connection.execute(
            text(
                "INSERT INTO invoice (invoice_number, supplier_name, supplier_id, po_ref,"
                " invoice_date, subtotal, tax_total, total, source_document_id, disposition,"
                " ingest_seq) VALUES ('INV-1', 'Acme', 1, 'PO-1', '2026-01-05', 1.00, 0.18, 1.18,"
                " 'doc-1', 'approved', 1)"
            )
        )
        migrate(connection)
        workspaces = connection.execute(text("SELECT id, demo_case_id, title FROM workspace")).all()
        scoped = connection.execute(
            text("SELECT workspace_id FROM supplier UNION ALL SELECT workspace_id FROM invoice")
        ).scalars()
        assert [tuple(w) for w in workspaces] == [(1, None, "Data from before workspaces")]
        assert list(scoped) == [1, 1]
        command.downgrade(alembic_config(connection), "0004")  # and back, data kept
        assert connection.execute(text("SELECT count(*) FROM invoice")).scalar() == 1


def test_0005_on_an_empty_database_creates_no_workspace(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        migrate(connection)
        assert connection.execute(text("SELECT count(*) FROM workspace")).scalar() == 0
