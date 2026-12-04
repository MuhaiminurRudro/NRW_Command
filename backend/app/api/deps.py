"""Shared API dependencies."""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from app.config import get_settings
from app.obs.logging import get_logger

log = get_logger("api")


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """Guard for /api/admin/*.

    If ADMIN_TOKEN is set, the X-Admin-Token header must match it (constant-time compare).
    If it is empty, the platform runs in documented demo mode: admin actions are allowed and logged.
    """
    token = get_settings().admin_token
    if not token:
        log.info("admin_action_demo_mode")
        return
    if not x_admin_token or not hmac.compare_digest(x_admin_token, token):
        raise HTTPException(status_code=401, detail="admin token required (X-Admin-Token)")
