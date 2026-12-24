"""
HMAC-signed token authentication.

Two token families share one signing key, so every payload carries an explicit
``typ`` and each verifier refuses the other family — otherwise a user token
would validate as an admin token (same signature, same secret).

  • admin — issued by /api/admin/login, 1 h TTL, auto-refreshed. Kept in an
            HttpOnly cookie; the session behind it lives in ref_admin_sessions,
            so signing out or changing the password really ends it.
  • user  — issued by /api/login and /api/register, 30 day TTL. Everything the
            API does on behalf of a member is keyed off this token, never off a
            user_id supplied by the client.
"""

import json
import secrets
import time
import hmac
import hashlib
import base64

from flask import request, g, jsonify

from .config import SECRET_KEY

ADMIN_TOKEN_TTL = 3600  # 1 hour
ADMIN_TOKEN_REFRESH = 1800  # refresh after 30 min
# A refreshed token used to live forever while the tab stayed open. The sign-in
# time now travels with every refresh, and a session ends a day after it.
ADMIN_SESSION_MAX = 24 * 3600
USER_TOKEN_TTL = 30 * 24 * 3600  # 30 days


def _sign(payload_str: str) -> str:
    return hmac.new(SECRET_KEY.encode(), payload_str.encode(), hashlib.sha256).hexdigest()


def _encode(payload: dict) -> str:
    payload_str = json.dumps(payload, separators=(',', ':'), sort_keys=True)
    return base64.urlsafe_b64encode(f"{payload_str}|{_sign(payload_str)}".encode()).decode()


def _decode(token_str: str) -> dict | None:
    """Verify the signature and return the payload, or None if tampered."""
    try:
        decoded = base64.urlsafe_b64decode(token_str).decode()
        payload_str, sig = decoded.rsplit("|", 1)
        if not hmac.compare_digest(sig, _sign(payload_str)):
            return None
        payload = json.loads(payload_str)
        # RefSale never puts an issuer in its tokens; the cooperative always
        # does. If both sites were set up with the same SERVER_SECRET, this is
        # what stops a cooperative token (admin included) from working here.
        if not isinstance(payload, dict) or "iss" in payload:
            return None
        return payload
    except Exception:
        return None


def _bearer_token(fallback_header: str) -> str:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return request.headers.get(fallback_header, "")


# ══════════════════════════════════════════════════
# ADMIN TOKENS
# ══════════════════════════════════════════════════
# The token never reaches scripts. The browser sends it only to our API and to
# the exchange that opens the cooperative's and the game's admin pages — not
# with pages, pictures or the game itself. It counts only next to the
# X-Admin-Request header: another site cannot add that header, and an admin
# shopping in the same browser stays an ordinary customer for the shop's API.
ADMIN_COOKIE = "refsale_admin"
ADMIN_COOKIE_PATHS = ("/api/", "/kokonkoop/api/admin/")
ADMIN_HEADER = "X-Admin-Request"


def _create_admin_token(admin_info: dict) -> str:
    now = int(time.time())
    return _encode({
        "typ": "admin",
        "id": admin_info.get("id", 0),
        "u": admin_info.get("username") or admin_info.get("u") or "admin",
        "n": str(admin_info.get("display_name") or admin_info.get("n") or "")[:120],
        "sid": admin_info["sid"],
        "ts": now,
        "auth": int(admin_info.get("auth") or now),  # when the admin signed in
    })


def _pw_mark(stored_password: str) -> str:
    """Ties a session to the password it was opened with, without storing it."""
    return hmac.new(SECRET_KEY.encode(), b"admin-session:" + (stored_password or "").encode(), hashlib.sha256).hexdigest()[:40]


def _stored_admin_password(cur, admin_id: int) -> str:
    if admin_id:
        cur.execute("SELECT password AS value FROM coop_admins WHERE id = %s", (admin_id,))
    else:
        cur.execute("SELECT value FROM coop_settings WHERE key = 'admin_password'")
    return ((cur.fetchone() or {}).get("value") or "")


def start_admin_session(cur, admin_id: int) -> str:
    """Open a session after a correct password. Returns its id."""
    sid = secrets.token_urlsafe(24)
    cur.execute("DELETE FROM ref_admin_sessions WHERE created_at < NOW() - INTERVAL '30 days'")
    cur.execute(
        "INSERT INTO ref_admin_sessions (sid, admin_id, pw_mark, ip, user_agent) VALUES (%s, %s, %s, %s, %s)",
        (sid, admin_id, _pw_mark(_stored_admin_password(cur, admin_id)),
         (request.headers.get("X-Real-IP") or request.remote_addr or "")[:64],
         (request.headers.get("User-Agent") or "")[:300]),
    )
    return sid


# sid -> (alive, checked at). A session ended elsewhere stops working within
# this many seconds (per worker); in the worker that ended it — at once.
_admin_sessions: dict[str, tuple[bool, float]] = {}
ADMIN_CACHE_TTL = 15


def forget_admin_sessions():
    _admin_sessions.clear()


def admin_session_alive(sid: str, admin_id: int | None = None) -> bool:
    if not sid:
        return False
    now = time.time()
    hit = _admin_sessions.get(sid)
    if hit and now - hit[1] < ADMIN_CACHE_TTL:
        return hit[0]
    try:
        from .db import get_db
        with get_db() as cur:
            cur.execute(
                """SELECT admin_id, pw_mark, last_seen_at < NOW() - INTERVAL '5 minutes' AS stale
                   FROM ref_admin_sessions
                   WHERE sid = %s AND revoked_at IS NULL AND created_at > NOW() - make_interval(secs => %s)""",
                (sid, ADMIN_SESSION_MAX),
            )
            row = cur.fetchone()
            alive = False
            if row and (admin_id is None or row["admin_id"] == admin_id):
                stored = _stored_admin_password(cur, row["admin_id"])  # empty when the admin was deleted
                alive = bool(stored) and hmac.compare_digest(row["pw_mark"], _pw_mark(stored))
                if alive and row["stale"]:
                    cur.execute("UPDATE ref_admin_sessions SET last_seen_at = NOW() WHERE sid = %s", (sid,))
    except Exception as e:
        print(f"[admin session] check failed: {e}")
        return bool(hit and hit[0])  # DB hiccup: only a session seen alive goes on
    if len(_admin_sessions) > 2000:
        _admin_sessions.clear()
    _admin_sessions[sid] = (alive, now)
    return alive


def _verify_admin_token() -> bool:
    by_cookie = request.headers.get(ADMIN_HEADER) == "1" and bool(request.cookies.get(ADMIN_COOKIE))
    token_str = request.cookies.get(ADMIN_COOKIE) if by_cookie else _bearer_token("X-Admin-Token")
    if not token_str:
        return False
    payload = _decode(token_str)
    if not payload or payload.get("typ") != "admin":
        return False
    now = time.time()
    if now - payload.get("ts", 0) > ADMIN_TOKEN_TTL:
        return False
    if now - payload.get("auth", payload.get("ts", 0)) > ADMIN_SESSION_MAX:
        return False
    try:
        admin_id = int(payload.get("id") or 0)
    except (TypeError, ValueError):
        return False
    if not admin_session_alive(str(payload.get("sid") or ""), admin_id):
        return False
    g.admin_payload = payload
    g.admin_by_cookie = by_cookie
    return True


def is_admin_request() -> bool:
    """True when the caller presents a valid admin token.

    Used by the shared support/chat endpoints, which serve both the admin panel
    and members through the same URL.
    """
    if getattr(g, 'admin_payload', None):
        return True
    return _verify_admin_token()


def set_admin_cookie(response, token: str):
    secure = bool(request.is_secure or request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip() == "https")
    for path in ADMIN_COOKIE_PATHS:
        response.set_cookie(ADMIN_COOKIE, token, max_age=ADMIN_TOKEN_TTL, httponly=True, secure=secure,
                            samesite="Strict", path=path)
    return response


def clear_admin_cookie(response):
    for path in ADMIN_COOKIE_PATHS:
        response.delete_cookie(ADMIN_COOKIE, path=path)
    # The session the cooperative's and the game's admin pages made from ours
    response.delete_cookie("kokonkoop_admin_session", path="/kokonkoop/")
    return response


def admin_token_refresh(response):
    """Renew the cookie when its token is older than 30 min."""
    try:
        payload = getattr(g, 'admin_payload', None)
        if payload and getattr(g, 'admin_by_cookie', False) and not getattr(g, 'admin_signed_out', False):
            if time.time() - payload.get("ts", 0) > ADMIN_TOKEN_REFRESH:
                set_admin_cookie(response, _create_admin_token(payload))
    except Exception:
        pass
    return response


# ══════════════════════════════════════════════════
# USER TOKENS
# ══════════════════════════════════════════════════
def create_user_token(user_id: int) -> str:
    return _encode({"typ": "user", "uid": int(user_id), "ts": int(time.time())})


# Tokens are stateless, so a password change can't delete them. Instead every
# token is checked against the account's last password change: tokens older
# than it are dead. The lookup is cached briefly so this doesn't add a query to
# every single request — a revocation takes effect within PW_CACHE_TTL seconds
# (per gunicorn worker).
PW_CACHE_TTL = 60
# uid -> (password_changed_at epoch, blocked, cached_at)
_account_cache: dict[int, tuple[float, bool, float]] = {}


def _account_state(uid: int) -> tuple[float, bool]:
    """(last password change as epoch seconds, is_blocked) for an account."""
    now = time.time()
    hit = _account_cache.get(uid)
    if hit and now - hit[2] < PW_CACHE_TTL:
        return hit[0], hit[1]
    try:
        from .db import get_db
        with get_db() as cur:
            cur.execute(
                "SELECT password_changed_at, is_blocked FROM coop_users WHERE id = %s LIMIT 1",
                (uid,)
            )
            row = cur.fetchone()
        changed = row.get("password_changed_at") if row else None
        state = (changed.timestamp() if changed else 0.0, bool(row and row.get("is_blocked")))
    except Exception:
        # DB down or column not migrated yet — keep the last known answer
        # rather than logging the whole site out.
        return (hit[0], hit[1]) if hit else (0.0, False)
    _account_cache[uid] = (state[0], state[1], now)
    return state


def invalidate_user_tokens(user_id: int) -> None:
    """Drop the cached account state so a change applies immediately here."""
    _account_cache.pop(int(user_id), None)


def auth_user_id() -> int | None:
    """Authenticated member id from the signed token, or None for guests."""
    cached = getattr(g, '_auth_uid', False)
    if cached is not False:
        return cached
    uid = None
    token_str = _bearer_token("X-User-Token")
    if token_str:
        payload = _decode(token_str)
        if payload and payload.get("typ") == "user" and time.time() - payload.get("ts", 0) <= USER_TOKEN_TTL:
            try:
                uid = int(payload.get("uid"))
            except (TypeError, ValueError):
                uid = None
            if uid is not None:
                changed_at, blocked = _account_state(uid)
                if blocked or payload.get("ts", 0) < changed_at:
                    # Issued before the password changed, or the account was
                    # blocked since. Either way the session is over.
                    uid = None
    g._auth_uid = uid
    return uid


def _unauthorized():
    return jsonify({"error": "Требуется вход в аккаунт"}), 401


def _forbidden():
    return jsonify({"error": "Нет доступа"}), 403


def require_auth():
    """(user_id, None) when authenticated, else (None, 401-response)."""
    uid = auth_user_id()
    if uid is None:
        return None, _unauthorized()
    return uid, None


def require_self(user_id):
    """None when the caller owns `user_id`, else an error response.

    Admins pass through so the admin panel can reuse member-facing endpoints.
    """
    uid = auth_user_id()
    if uid is None:
        return None if is_admin_request() else _unauthorized()
    try:
        if int(uid) != int(user_id):
            return _forbidden()
    except (TypeError, ValueError):
        return _forbidden()
    return None


def require_owner_of(user_id):
    """Like require_self, but for what only the person may change: an admin
    is refused too. Customers' own details are theirs, not the panel's."""
    uid = auth_user_id()
    if uid is None:
        return _unauthorized()
    try:
        return None if int(uid) == int(user_id) else _forbidden()
    except (TypeError, ValueError):
        return _forbidden()


def claimed_user_id(claimed):
    """Reconcile a client-supplied user_id with the token.

    Returns (effective_user_id, error_response). A guest (no token, no claim)
    yields (None, None); claiming somebody else's id is rejected outright.
    """
    uid = auth_user_id()
    if claimed in (None, '', 0, '0'):
        return uid, None
    try:
        claimed_int = int(claimed)
    except (TypeError, ValueError):
        return uid, None
    if uid is None:
        return None, _unauthorized()
    if uid != claimed_int:
        return None, _forbidden()
    return uid, None
