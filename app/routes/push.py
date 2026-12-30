"""Web push subscriptions and the buyer's notification settings.

Also POST /api/internal/notify: pushes handed over by the cooperative (its
dice game: a prize won, a prize deadline close, "your match is ready"). The
cooperative signs the batch with REFSALE_LINK_SECRET, the same value in both
sites' .env: HMAC-SHA256 of "refsale-link:<ts>.<body>", ±120 s. The edge nginx
does not route /api/internal/ from outside.
"""
import hashlib
import hmac
import json
import os
import time

from flask import Blueprint, request, jsonify

from ..auth import require_auth
from ..db import get_db
from ..notify import MAX_DEVICES, push_endpoint_ok, vapid_public_key, notify_user, push_many
from ..utils import rate_limited

bp = Blueprint('push', __name__)


@bp.route("/api/push/key")
def push_key():
    try:
        return jsonify({"publicKey": vapid_public_key()})
    except Exception as e:
        print(f"[/api/push/key] {e}")
        return jsonify({"error": "Уведомления недоступны"}), 503


@bp.route("/api/push/subscribe", methods=["POST"])
def push_subscribe():
    if rate_limited(20, "push-subscribe"):
        return jsonify({"error": "Слишком много попыток. Подождите минуту."}), 429
    uid, err = require_auth()
    if err:
        return err
    sub = (request.json or {}).get("subscription") or {}
    endpoint = str(sub.get("endpoint") or "")
    keys = sub.get("keys") or {}
    p256dh, auth = str(keys.get("p256dh") or ""), str(keys.get("auth") or "")
    if len(endpoint) > 1000 or not push_endpoint_ok(endpoint) or not p256dh or not auth or len(p256dh) > 200 or len(auth) > 100:
        return jsonify({"error": "Неверная подписка"}), 400
    agent = (request.headers.get("User-Agent") or "")[:300]
    with get_db() as cur:
        # One device, one row; the same browser signing in as someone else moves to them
        cur.execute(
            """INSERT INTO ref_push_subscriptions (user_id, endpoint, p256dh, auth, user_agent)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (endpoint) DO UPDATE SET user_id = EXCLUDED.user_id, p256dh = EXCLUDED.p256dh,
                   auth = EXCLUDED.auth, user_agent = EXCLUDED.user_agent""",
            (uid, endpoint, p256dh, auth, agent),
        )
        # Old devices give way to new ones
        cur.execute(
            """DELETE FROM ref_push_subscriptions WHERE user_id = %s AND id NOT IN
               (SELECT id FROM ref_push_subscriptions WHERE user_id = %s ORDER BY (endpoint = %s) DESC, id DESC LIMIT %s)""",
            (uid, uid, endpoint, MAX_DEVICES),
        )
    return jsonify({"ok": True})


@bp.route("/api/push/unsubscribe", methods=["POST"])
def push_unsubscribe():
    uid, err = require_auth()
    if err:
        return err
    endpoint = str((request.json or {}).get("endpoint") or "")
    with get_db() as cur:
        cur.execute("DELETE FROM ref_push_subscriptions WHERE endpoint = %s AND user_id = %s", (endpoint, uid))
    return jsonify({"ok": True})


@bp.route("/api/push/test", methods=["POST"])
def push_test():
    if rate_limited(5, "push-test"):
        return jsonify({"error": "Слишком много попыток. Подождите минуту."}), 429
    uid, err = require_auth()
    if err:
        return err
    notify_user(uid, key="test", title="Уведомления включены",
                body="Так будут приходить ответы менеджера и новые статусы заказа.",
                url="/orders", email=False)
    return jsonify({"ok": True})


@bp.route("/api/notify/settings", methods=["GET", "PATCH"])
def notify_settings():
    uid, err = require_auth()
    if err:
        return err
    with get_db() as cur:
        if request.method == "PATCH":
            d = request.json or {}
            if "email" in d:
                cur.execute("UPDATE coop_users SET notify_email = %s WHERE id = %s", (bool(d["email"]), uid))
            if "game" in d:
                cur.execute("UPDATE coop_users SET notify_game = %s WHERE id = %s", (bool(d["game"]), uid))
        cur.execute("SELECT COALESCE(notify_email, TRUE) AS email, COALESCE(notify_game, TRUE) AS game FROM coop_users WHERE id = %s", (uid,))
        row = cur.fetchone() or {}
        cur.execute("SELECT COUNT(*) AS n FROM ref_push_subscriptions WHERE user_id = %s", (uid,))
        devices = (cur.fetchone() or {}).get("n", 0)
    return jsonify({"email": bool(row.get("email", True)), "game": bool(row.get("game", True)), "push_devices": devices})


def _signed_by_coop(body: bytes) -> bool:
    secret = (os.environ.get("REFSALE_LINK_SECRET") or "").strip()
    ts = request.headers.get("X-Link-Timestamp", "")
    sig = (request.headers.get("X-Link-Signature") or "").lower()
    if len(secret) < 32 or not ts.isdigit() or abs(time.time() - int(ts)) > 120:
        return False
    expected = hmac.new(secret.encode(), f"refsale-link:{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


@bp.route("/api/internal/avatars", methods=["POST"])
def internal_avatars():
    """Pictures of members, asked by the cooperative for itself and the game:
    one avatar for every RefSale project. {user_ids: [...]} -> {avatars: {id: url}},
    "" for a member without one; unknown and deleted accounts are "" too, so
    a picture taken down here disappears everywhere."""
    body = request.get_data(cache=False) or b""
    if len(body) > 64 * 1024 or not _signed_by_coop(body):
        return jsonify({"error": "Доступ запрещён"}), 403
    try:
        ids = [int(i) for i in (json.loads(body.decode("utf-8")).get("user_ids") or [])[:500]]
    except (ValueError, TypeError, AttributeError):
        return jsonify({"error": "Неверный запрос"}), 400
    avatars = {str(i): "" for i in ids}
    if ids:
        with get_db() as cur:
            cur.execute("SELECT id, avatar_url FROM coop_users WHERE id = ANY(%s) AND deleted_at IS NULL", (ids,))
            for r in cur.fetchall():
                avatars[str(r["id"])] = r["avatar_url"] or ""
    return jsonify({"avatars": avatars})


@bp.route("/api/internal/notify", methods=["POST"])
def internal_notify():
    body = request.get_data(cache=False) or b""
    if len(body) > 512 * 1024 or not _signed_by_coop(body):
        return jsonify({"error": "Доступ запрещён"}), 403
    try:
        raw = json.loads(body.decode("utf-8")).get("messages") or []
    except (ValueError, AttributeError):
        return jsonify({"error": "Неверный запрос"}), 400
    items = []
    for m in raw[:200]:
        if not isinstance(m, dict):
            continue
        try:
            user_id = int(m.get("user_id") or 0)
            ttl = max(60, min(86400, int(m.get("ttl") or 3600)))
        except (TypeError, ValueError):
            continue
        title = str(m.get("title") or "").strip()[:120]
        url = str(m.get("url") or "/").strip()[:255]
        if user_id <= 0 or not title:
            continue
        # A tapped notification opens a page of our own site only
        if not url.startswith("/") or url.startswith("//") or "\\" in url:
            url = "/"
        items.append({"user_id": user_id, "title": title, "body": str(m.get("body") or "")[:240],
                      "url": url, "key": str(m.get("key") or "game")[:160], "ttl": ttl})
    if not items:
        return jsonify({"ok": True, "sent": 0})
    with get_db() as cur:
        # Only live accounts that did not switch game notifications off
        cur.execute(
            """SELECT id FROM coop_users WHERE id = ANY(%s) AND COALESCE(notify_game, TRUE)
               AND NOT COALESCE(is_blocked, FALSE) AND deleted_at IS NULL""",
            (list({i["user_id"] for i in items}),),
        )
        allowed = {r["id"] for r in cur.fetchall()}
    items = [i for i in items if i["user_id"] in allowed]
    push_many(items)
    return jsonify({"ok": True, "sent": len(items)})
