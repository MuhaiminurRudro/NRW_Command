"""Load models from MODEL_DIR, or train and save them when missing. Cached per process."""
from __future__ import annotations

import threading
from pathlib import Path

import joblib
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ml.training import MODEL_VERSION, ModelBundle, train_all
from app.obs.logging import get_logger

log = get_logger("models")
_lock = threading.Lock()
_cache: dict[str, ModelBundle] = {}


def _path(model_dir: Path) -> Path:
    return model_dir / f"{MODEL_VERSION}.joblib"


def get_models(session: Session | None, *, retrain: bool = False) -> ModelBundle:
    """Return the cached bundle; else load from disk; else train (needs the seeded DB) and save."""
    model_dir = get_settings().model_dir
    key = str(model_dir)
    with _lock:
        if not retrain and key in _cache:
            return _cache[key]
        path = _path(model_dir)
        bundle: ModelBundle | None = None
        if not retrain and path.exists():
            try:
                bundle = joblib.load(path)
                log.info("models_loaded", path=str(path), version=bundle.version)
            except Exception as exc:  # noqa: BLE001 - a corrupt file is retrained, not fatal
                log.warning("models_load_failed", path=str(path), error=repr(exc))
                bundle = None
        if bundle is None:
            bundle = train_all(session)
            log.info("models_trained", version=bundle.version, **{k: v for k, v in bundle.meta.items()
                                                                   if not isinstance(v, dict)})
            if bundle.temporal_lr is not None:  # only persist a complete bundle
                try:
                    model_dir.mkdir(parents=True, exist_ok=True)
                    joblib.dump(bundle, path)
                except OSError as exc:
                    log.warning("models_save_failed", path=str(path), error=repr(exc))
        _cache[key] = bundle
        return bundle


def clear_cache() -> None:
    with _lock:
        _cache.clear()
