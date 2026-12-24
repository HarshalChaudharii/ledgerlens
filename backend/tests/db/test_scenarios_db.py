"""Every dev-matching-v2 scenario persisted through PostgreSQL (`pnpm run check:db`).

Each world is written to one migrated throwaway database, loaded back and matched there. The
result must equal in-memory matching and the frozen expectation. The throwaway database is
emptied between scenarios; the development database is never touched (``tests/db/pg.py``)."""

import json

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from ledgerlens.db.base import Base
from ledgerlens.matching.match import detect, route
from ledgerlens.matching.repository import ingest_and_match, load_world
from ledgerlens.synthetic.scenarios import RULES, load_world_file
from tests.db.test_repository import persist, remap
from tests.synthetic.test_scenarios import SCENARIOS_V2, _ground_truth

pytestmark = pytest.mark.postgres


def test_every_v2_scenario_round_trips_and_matches_through_postgres(
    migrated_engine: Engine,
) -> None:
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    paths = sorted((SCENARIOS_V2 / "world").glob("*.json"))
    assert len(paths) == 50
    for path in paths:
        document, seq, world = load_world_file(path)
        expected = json.loads((SCENARIOS_V2 / "expected" / path.name).read_text(encoding="utf-8"))
        with Session(migrated_engine) as session, session.begin():
            ws, ids = persist(session, world)
        stored_world = remap(world, ids)
        with Session(migrated_engine) as session:
            assert load_world(session, workspace_id=ws, as_of=world.as_of) == stored_world, document

        subject = _ground_truth(document)
        with Session(migrated_engine) as session:
            row, result, routing = ingest_and_match(
                session,
                subject,
                workspace_id=ws,
                source_document_id=document,
                ingest_seq=seq,
                as_of=world.as_of,
            )
            invoice_id = row.id
        in_memory = detect(subject, document_id=str(invoice_id), ingest_seq=seq, world=stored_world)
        assert result == in_memory, document
        assert routing == route(result), document
        assert (result.status, routing.route) == (expected["status"], expected["route"]), document
        assert {r: r in result.flags for r in RULES} == {
            r: v["flag"] for r, v in expected["rules"].items()
        }, document

        with migrated_engine.begin() as connection:  # the throwaway database only
            connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
