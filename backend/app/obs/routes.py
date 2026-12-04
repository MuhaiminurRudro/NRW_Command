"""Route template for metrics labels (e.g. /api/cases/{case_id}, never the raw path)."""
from __future__ import annotations

from starlette.requests import Request
from starlette.routing import Match


def route_template(request: Request) -> str:
    # Routing sets scope["route"]. Answers the DB guard gives itself (cached reads, read-only 503s) never reach
    # the router, so resolve the template here; otherwise they would be labelled "unmatched" or by raw path.
    route = request.scope.get("route")
    if route is not None:
        return getattr(route, "path", "unmatched")
    for candidate in request.app.router.routes:
        match, _ = candidate.matches(request.scope)
        if match == Match.FULL:
            return getattr(candidate, "path", "unmatched")
    return "unmatched"
