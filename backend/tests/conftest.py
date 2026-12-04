from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
# Local checkout: <repo>/Data_Pack/Data_Pack. Inside the api container the pack is mounted at /data.
_candidates = [REPO_ROOT / "Data_Pack" / "Data_Pack", Path("/data")]
DATA_DIR = next((p for p in _candidates if (p / "schemas").is_dir()), _candidates[0])
MOCK_QUEUE = REPO_ROOT / "frontend" / "src" / "mocks" / "queue.json"


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    """Point the app at a throwaway database and the real Data_Pack."""
    from app.config import get_settings

    monkeypatch.setenv("DATA_DIR", str(DATA_DIR))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("SEED_ON_START", "false")
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("FAULTS", raising=False)
    monkeypatch.delenv("AS_OF", raising=False)
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def client(app_env):
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def seeded_template(tmp_path_factory) -> Path:
    """Build one seeded database (baseline + generated history) per test session."""
    import os

    from sqlalchemy import text

    from app import db
    from app.config import get_settings
    from app.ingest.seed import seed_all

    path = tmp_path_factory.mktemp("template") / "seeded.db"
    saved = {k: os.environ.get(k) for k in ("DATA_DIR", "DB_PATH", "LOG_LEVEL")}
    os.environ.update({"DATA_DIR": str(DATA_DIR), "DB_PATH": str(path), "LOG_LEVEL": "WARNING"})
    get_settings.cache_clear()
    try:
        engine = db.init_engine(path)
        db.init_db()
        with db.new_session() as session:
            seed_all(session, DATA_DIR)
        with engine.connect() as conn:
            conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        engine.dispose()
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
    return path


@pytest.fixture
def seeded_client(app_env, seeded_template):
    """A TestClient on a fresh copy of the seeded database."""
    import shutil

    from app.main import create_app

    shutil.copyfile(seeded_template, app_env / "test.db")
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def session(seeded_client):
    from app import db

    with db.new_session() as s:
        yield s


@pytest.fixture(scope="session")
def trained_models(seeded_template):
    """Train the CPU models once per test session on the seeded template (read-only use)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.ml.training import train_all

    engine = create_engine(f"sqlite:///{seeded_template}")
    try:
        with Session(engine) as s:
            return train_all(s)
    finally:
        engine.dispose()


@pytest.fixture
def models_cached(app_env, trained_models):
    """Pre-load the trained bundle into the model store for this test's MODEL_DIR (skips retraining)."""
    from app.config import get_settings
    from app.ml import store

    store._cache[str(get_settings().model_dir)] = trained_models
    yield trained_models
    store.clear_cache()
