"""Alembic migrations against a throwaway PostgreSQL database (`pnpm run check:db`)."""

from decimal import Decimal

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
    "live_charge",  # M7.1 review (0007)
    "investigation_run",  # M7.3 (0008)
    "recommendation",
    "review",  # M7.4 (0009)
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
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0010"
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


def test_0007_copies_live_jobs_into_the_ledger_and_downgrades(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        migrate(connection, "0006")
        connection.execute(
            text(
                "INSERT INTO workspace (id, title) VALUES (1, 'W');"
                " INSERT INTO document (id, workspace_id, sha256, filename, media_type,"
                " size_bytes, pages, page_sizes, origin) VALUES (1, 1, repeat('a', 64), 'a.pdf',"
                " 'application/pdf', 1, 1, '[]', 'upload');"
                " INSERT INTO job (id, workspace_id, kind, target_id, mode, status, attempt,"
                " error_code, cost_usd) VALUES"
                " (1, 1, 'extraction', 1, 'live', 'failed', 1, 'provider_error', 0.003),"
                " (2, 1, 'extraction', 1, 'live', 'running', 2, NULL, 0.003),"
                " (3, 1, 'extraction', 1, 'rules', 'failed', 1, 'x', 0)"
            )
        )
        migrate(connection)
        rows = connection.execute(
            text("SELECT job_id, reserved_usd, amount_usd, basis FROM live_charge ORDER BY 1")
        ).all()
        assert [tuple(r) for r in rows] == [
            (1, Decimal("0.003"), Decimal("0.003"), "unknown"),
            (2, Decimal("0.003"), Decimal("0.003"), "reserved"),
        ]
        reserved = connection.execute(text("SELECT reserved_usd FROM job ORDER BY id")).scalars()
        assert list(reserved) == [Decimal("0.003"), Decimal("0.003"), Decimal("0")]
        command.downgrade(alembic_config(connection), "0006")  # and back, jobs kept
        assert connection.execute(text("SELECT count(*) FROM job")).scalar() == 3


def test_0008_scopes_contracts_and_its_downgrade_keeps_the_global_corpus(
    empty_engine: Engine,
) -> None:
    with empty_engine.begin() as connection:
        migrate(connection, "0007")
        connection.execute(
            text(
                "INSERT INTO workspace (id, title) VALUES (1, 'W');"
                " INSERT INTO contract_version (contract_id, supplier_name, version,"
                " effective_from, signed_date, text)"
                " VALUES ('C-1', 'S', 'base', '2026-01-01', '2026-01-01', 'global')"
            )
        )
        migrate(connection)
        connection.execute(  # the same contract id and version, now in a workspace
            text(
                "INSERT INTO supplier (id, workspace_id, name) VALUES (1, 1, 'S');"
                " INSERT INTO contract_version (workspace_id, supplier_id, contract_id,"
                " supplier_name, version, effective_from, signed_date, text)"
                " VALUES (1, 1, 'C-1', 'S', 'base', '2026-01-01', '2026-01-01', 'scoped')"
            )
        )
        rows = connection.execute(
            text("SELECT workspace_id, text FROM contract_version ORDER BY id")
        ).all()
        assert [tuple(r) for r in rows] == [(None, "global"), (1, "scoped")]
        command.downgrade(alembic_config(connection), "0007")  # workspace copies are dropped
        kept = connection.execute(text("SELECT text FROM contract_version")).scalars()
        assert list(kept) == ["global"]
        assert connection.execute(text("SELECT count(*) FROM workspace")).scalar() == 1


def test_0005_on_an_empty_database_creates_no_workspace(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        migrate(connection)
        assert connection.execute(text("SELECT count(*) FROM workspace")).scalar() == 0


def test_0010_round_trip_preserves_review_history(empty_engine: Engine) -> None:
    from sqlalchemy.orm import Session

    from tests.db.test_investigation_models import _graph
    from tests.db.test_review_models import _review

    with empty_engine.begin() as connection:
        migrate(connection, "0009")
    with Session(empty_engine) as session, session.begin():
        _, rec, _ = _graph(session)
        session.add(_review(rec))
    with empty_engine.begin() as connection:
        data = text("SELECT * FROM review")
        old = connection.execute(data).one()
        migrate(connection)
        assert connection.execute(data).one() == old
        command.downgrade(alembic_config(connection), "0009")
        assert connection.execute(data).one() == old
        migrate(connection)
        assert connection.execute(data).one() == old
