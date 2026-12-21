"""Sections served by the edge nginx: the cooperative (/kokonkoop) and the
dice game (/poker). Each has its own switch.

The edge nginx asks /api/kokonkoop/gate and /api/poker/gate before serving
them (its auth_request): 204 lets the visitor in, 403 turns them back to the
main page. The admin switches them with checkboxes; the cooperative's own
admin panel (the game is managed there too) works either way.
"""
from flask import Blueprint, Response

from ..db import get_db

bp = Blueprint('kokonkoop', __name__)


def _setting(cur, key: str) -> str:
    cur.execute("SELECT value FROM coop_settings WHERE key = %s", (key,))
    return ((cur.fetchone() or {}).get("value") or "").strip()


def kokonkoop_enabled(cur) -> bool:
    return _setting(cur, "kokonkoop_enabled") == "true"


def poker_enabled(cur) -> bool:
    """The game used to open and close with the cooperative: until the admin
    touches its own checkbox, it stays as it was."""
    return (_setting(cur, "poker_enabled") or _setting(cur, "kokonkoop_enabled")) == "true"


def _gate(check) -> Response:
    try:
        with get_db() as cur:
            on = check(cur)
    except Exception:
        on = False
    return Response(status=204 if on else 403)


@bp.route("/api/kokonkoop/gate")
def kokonkoop_gate():
    return _gate(kokonkoop_enabled)


@bp.route("/api/poker/gate")
def poker_gate():
    return _gate(poker_enabled)
