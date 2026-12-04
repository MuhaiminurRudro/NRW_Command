"""Write-invalidated cache for the hot reads (Phase 8): fast repeats, never stale after a committed write."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app import db, readcache
from app.obs.metrics import READ_CACHE

CO = {"X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator"}


@pytest.fixture
def api(seeded_client, models_cached):
    assert seeded_client.post("/api/recompute").status_code == 200
    return seeded_client


def hits(endpoint: str) -> float:
    return READ_CACHE.labels(endpoint, "hit")._value.get()


def test_repeated_reads_are_cache_hits_with_identical_bodies(api):
    first = api.get("/api/queue")
    before = hits("queue")
    second = api.get("/api/queue")
    assert second.status_code == 200 and second.content == first.content
    assert second.headers["content-type"].startswith("application/json")
    assert hits("queue") == before + 1
    d1 = api.get("/api/dma/DMA-GUL-014")
    before = hits("dma")
    assert api.get("/api/dma/DMA-GUL-014").content == d1.content and hits("dma") == before + 1


def test_case_transition_shows_in_the_queue_at_once(api):
    gul = next(i for i in api.get("/api/queue").json()["items"] if i["dma_id"] == "DMA-GUL-014")
    assert gul["case"]["status"] == "new"
    r = api.post(f"/api/cases/{gul['case']['case_id']}/transition", headers=CO,
                 json={"action": "assign", "assignee": "CREW-N1"})
    assert r.status_code == 200
    gul = next(i for i in api.get("/api/queue").json()["items"] if i["dma_id"] == "DMA-GUL-014")
    assert gul["case"]["status"] == "assigned" and gul["case"]["assignee"] == "CREW-N1"


def test_ingest_shows_in_dma_detail_at_once(api):
    before = api.get("/api/dma/DMA-GUL-014").json()
    assert next(w for w in before["work_orders"] if w["wo_id"] == "WO-8831")["status"] == "open"
    assert api.post("/api/scenarios/e/replay").status_code == 200
    after = api.get("/api/dma/DMA-GUL-014").json()
    assert next(w for w in after["work_orders"] if w["wo_id"] == "WO-8831")["status"] == "closed"
    assert after["series"][-1]["ts"] == "2025-12-02T00:00:00Z" != before["series"][-1]["ts"]


def test_unknown_dma_is_404_and_not_cached(api):
    assert api.get("/api/dma/DMA-XXX-999").status_code == 404
    assert "dma:DMA-XXX-999" not in readcache._cache
    assert api.get("/api/dma/DMA-XXX-999").status_code == 404


def test_only_committed_writes_invalidate(api):
    g = readcache.generation()
    with db.new_session() as s:  # read-only work: no bump
        s.execute(text("SELECT count(*) FROM dma_metrics")).scalar()
    assert readcache.generation() == g
    with db.new_session() as s:  # a write that is rolled back: no bump
        s.execute(text("UPDATE dma SET name = name"))
        s.rollback()
    assert readcache.generation() == g
    with db.new_session() as s:  # a committed write: bump
        s.execute(text("UPDATE dma SET name = name"))
        s.commit()
    assert readcache.generation() == g + 1


def test_writes_from_another_process_are_seen(api, app_env):
    """A CLI replay (`docker compose exec api python -m app.cli scenario c`) writes from another process, through
    its own engine, so this process's hooks never fire. The data token it commits must still invalidate the cache."""
    import subprocess
    import sys
    from pathlib import Path

    first = api.get("/api/dma/DMA-GUL-014").json()
    before = hits("dma")
    assert api.get("/api/dma/DMA-GUL-014").json() == first and hits("dma") == before + 1  # served from the cache
    gen = readcache.generation()
    writer = "\n".join([
        "import sys",
        "from pathlib import Path",
        "from sqlalchemy import text",
        "from app import db",
        "db.init_engine(Path(sys.argv[1]))",
        "with db.new_session() as s:",
        "    s.execute(text(\"UPDATE dma SET name = 'Renamed by another process' WHERE dma_id = 'DMA-GUL-014'\"))",
        "    s.commit()",
    ])
    subprocess.run([sys.executable, "-c", writer, str(app_env / "test.db")], check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=120)
    assert readcache.generation() == gen  # this process saw nothing ...
    assert api.get("/api/dma/DMA-GUL-014").json()["dma"]["name"] == "Renamed by another process"  # ... but the token did
