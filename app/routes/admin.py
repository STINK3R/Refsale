"""
Admin API routes — all /api/admin/* endpoints.
Login endpoint is public; everything else requires token auth.
"""

import os
import re
import time
import hmac
import secrets

from flask import Blueprint, request, jsonify, g

from ..db import get_db, _row_to_dict, _rows_to_list
from ..utils import delete_unused_uploads, is_picture_url, login_wait, login_result, rate_limited_auth, check_brute_force, record_login_fail, record_login_success, hash_password, verify_password, safe_update, safe_insert, sanitize_string, validate_upload
from ..auth import (_create_admin_token, _verify_admin_token, _pw_mark, _stored_admin_password, clear_admin_cookie,
                    forget_admin_sessions, invalidate_user_tokens, set_admin_cookie, start_admin_session)
from ..email_service import email_user_blocked
from ..config import UPLOAD_DIR
from .. import audit

from .public import is_public_setting

bp = Blueprint('admin', __name__)


@bp.route("/api/admin/sso/me")
def api_admin_sso_me():
    """Return the verified RefSale admin identity to the cooperative backend.

    The app-level admin guard has already validated the bearer token before
    this handler runs. The cooperative uses this endpoint for a server-to-
    server exchange, so no RefSale admin token is trusted from the browser.
    """
    payload = getattr(g, "admin_payload", None)
    if not payload:
        return jsonify({"error": "Unauthorized"}), 401
    username = str(payload.get("u") or "admin")[:100]
    return jsonify({"admin": {
        "id": int(payload.get("id") or 0),
        "username": username,
        "display_name": str(payload.get("n") or username)[:255],
        "is_owner": audit.is_owner(),
        # The cooperative asks about this session again while its own lasts
        "sid": str(payload.get("sid") or ""),
        "auth": int(payload.get("auth") or 0),
    }})

# Auth guard is app-level in app/__init__.py — protects all /api/admin/* across all blueprints


# ── Login ──────────────────────────────────────
@bp.route("/api/admin/login", methods=["POST"])
def api_admin_login():
    if rate_limited_auth():
        return jsonify({"error": "Слишком много попыток. Подождите минуту."}), 429
    if check_brute_force():
        return jsonify({"error": "IP заблокирован на 5 минут из-за множества неудачных попыток входа."}), 429
    d = request.json or {}
    username = sanitize_string(d.get("username") or "", 100)
    password = (d.get("password") or "").strip()
    if not username or not password:
        return jsonify({"error": "Введите логин и пароль"}), 400
    guard = f"admin:{username.lower()}"
    try:
        with get_db() as cur:
            wait = login_wait(cur, guard)
            if wait:
                return jsonify({"error": f"Слишком много неверных паролей. Попробуйте через {wait} с."}), 429
            cur.execute("SELECT * FROM coop_admins WHERE username = %s LIMIT 1", (username,))
            admin = cur.fetchone()
            if admin:
                stored_pw = admin.get("password", "")
                if verify_password(password, stored_pw):
                    if not stored_pw.startswith('$2b$') and not stored_pw.startswith('$2a$'):
                        cur.execute("UPDATE coop_admins SET password = %s WHERE id = %s", (hash_password(password), admin['id']))
                    info = _row_to_dict(admin)
                    info.pop("password", None)
                    info_sid = start_admin_session(cur, int(info.get("id") or 0))
                    token = _create_admin_token({**info, "sid": info_sid})
                    record_login_success()
                    login_result(cur, guard, True)
                    audit.record(admin_id=int(info.get("id") or 0), admin_username=username,
                                 admin_name=info.get("display_name") or username,
                                 action="auth.login", label="Вход в админку", entity="auth")
                    return set_admin_cookie(jsonify({"admin": {k: info.get(k) for k in ("id", "username", "display_name")}}), token)
            if username == "admin":
                # Master password kept in coop_settings. No hardcoded fallback:
                # the old one shipped in this repo and in db/init.sql.
                cur.execute("SELECT value FROM coop_settings WHERE key = 'admin_password' LIMIT 1")
                row = cur.fetchone()
                master = (row["value"] if row else "") or ""
                ok = False
                if master.startswith('$2b$') or master.startswith('$2a$'):
                    ok = verify_password(password, master)
                elif master:
                    ok = hmac.compare_digest(password, master)
                if ok:
                    # Upgrade the stored plaintext to a bcrypt hash on first use,
                    # so a future settings leak can't hand over the account.
                    if not (master.startswith('$2b$') or master.startswith('$2a$')):
                        cur.execute(
                            "UPDATE coop_settings SET value = %s WHERE key = 'admin_password'",
                            (hash_password(password),)
                        )
                    info = {"id": 0, "username": "admin", "display_name": "Администратор", "is_owner": True}
                    info_sid = start_admin_session(cur, int(info.get("id") or 0))
                    token = _create_admin_token({**info, "sid": info_sid})
                    record_login_success()
                    login_result(cur, guard, True)
                    audit.record(admin_id=0, admin_username="admin", admin_name="Владелец",
                                 action="auth.login", label="Вход в админку", entity="auth")
                    return set_admin_cookie(jsonify({"admin": {k: info.get(k) for k in ("id", "username", "display_name")}}), token)
            login_result(cur, guard, False)
        record_login_fail()
        audit.record(admin_id=0, admin_username=username, admin_name=username,
                     action="auth.failed", label="Неудачная попытка входа", entity="auth", status=401)
        return jsonify({"error": "Неверный логин или пароль"}), 401
    except Exception as e:
        print(f"[admin login] {e}")
        return jsonify({"error": "Ошибка входа"}), 500


@bp.route("/api/admin/logout", methods=["POST"])
def api_admin_logout():
    """End this session for real: a copy of its token stops working too."""
    if _verify_admin_token():
        payload = g.admin_payload
        g.admin_signed_out = True
        try:
            with get_db() as cur:
                cur.execute("UPDATE ref_admin_sessions SET revoked_at = NOW() WHERE sid = %s", (str(payload.get("sid")),))
            forget_admin_sessions()
            audit.record(admin_id=int(payload.get("id") or 0), admin_username=str(payload.get("u") or ""),
                         action="auth.logout", label="Выход из админки", entity="auth")
        except Exception as e:
            print(f"[admin logout] {e}")
            return jsonify({"error": "Не удалось завершить сеанс. Повторите."}), 500
    return clear_admin_cookie(jsonify({"ok": True}))


@bp.route("/api/admin/sessions")
def api_admin_sessions():
    """Where the caller is signed in to the admin panel right now."""
    me = g.admin_payload
    with get_db() as cur:
        mark = _pw_mark(_stored_admin_password(cur, int(me.get("id") or 0)))
        cur.execute(
            """SELECT sid, ip, user_agent, created_at, last_seen_at FROM ref_admin_sessions
               WHERE admin_id = %s AND revoked_at IS NULL AND pw_mark = %s AND created_at > NOW() - INTERVAL '24 hours'
                 AND last_seen_at > NOW() - INTERVAL '70 minutes'
               ORDER BY last_seen_at DESC LIMIT 50""", (int(me.get("id") or 0), mark))
        rows = _rows_to_list(cur.fetchall())
    for r in rows:
        r["current"] = r.pop("sid") == me.get("sid")
    return jsonify(rows)


@bp.route("/api/admin/sessions/close-others", methods=["POST"])
def api_admin_close_other_sessions():
    me = g.admin_payload
    with get_db() as cur:
        cur.execute("UPDATE ref_admin_sessions SET revoked_at = NOW() WHERE admin_id = %s AND sid <> %s AND revoked_at IS NULL RETURNING sid",
                    (int(me.get("id") or 0), str(me.get("sid"))))
        closed = len(cur.fetchall())
    forget_admin_sessions()
    return jsonify({"ok": True, "closed": closed})


@bp.route("/api/admin/password", methods=["POST"])
def api_admin_change_password():
    """The admin's own password. Every other session of theirs ends."""
    if rate_limited_auth():
        return jsonify({"error": "Слишком много попыток. Подождите минуту."}), 429
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    current, new = str(d.get("current_password") or "").strip(), str(d.get("new_password") or "").strip()
    me = g.admin_payload
    admin_id, guard = int(me.get("id") or 0), f"admin:{str(me.get('u') or '').lower()}"
    # bcrypt reads the first 72 bytes only: a longer password would match by its beginning
    if len(new) < 12 or len(new.encode()) > 72:
        return jsonify({"error": "Новый пароль — от 12 символов, но не длиннее 72 (кириллицей — 36)"}), 400
    if new == current:
        return jsonify({"error": "Новый пароль совпадает со старым"}), 400
    with get_db() as cur:
        wait = login_wait(cur, guard)
        ok = not wait and verify_password(current, _stored_admin_password(cur, admin_id))
        if not wait:
            login_result(cur, guard, ok)
        if ok:
            if admin_id:
                cur.execute("UPDATE coop_admins SET password = %s WHERE id = %s", (hash_password(new), admin_id))
            else:
                cur.execute("UPDATE coop_settings SET value = %s WHERE key = 'admin_password'", (hash_password(new),))
            cur.execute("UPDATE ref_admin_sessions SET revoked_at = NOW() WHERE admin_id = %s AND sid <> %s AND revoked_at IS NULL",
                        (admin_id, str(me.get("sid"))))
            cur.execute("UPDATE ref_admin_sessions SET pw_mark = %s WHERE sid = %s",
                        (_pw_mark(_stored_admin_password(cur, admin_id)), str(me.get("sid"))))
    if wait:
        return jsonify({"error": f"Слишком много неверных паролей. Попробуйте через {wait} с."}), 429
    if not ok:
        return jsonify({"error": "Текущий пароль неверный"}), 403
    forget_admin_sessions()
    return jsonify({"ok": True})


# ── Bulk data ──────────────────────────────────
@bp.route("/api/admin/data")
def api_admin_data():
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_categories ORDER BY created_at ASC")
            cats = _rows_to_list(cur.fetchall())
            cur.execute("SELECT * FROM coop_products ORDER BY created_at ASC")
            prods = _rows_to_list(cur.fetchall())
            cur.execute("SELECT * FROM coop_orders ORDER BY created_at DESC")
            ords = _rows_to_list(cur.fetchall())
            cur.execute("SELECT * FROM coop_admins ORDER BY created_at ASC")
            admins = _rows_to_list(cur.fetchall())
            for a in admins:
                a.pop("password", None)
            cur.execute("SELECT * FROM coop_users ORDER BY created_at DESC")
            users = _rows_to_list(cur.fetchall())
            for u in users:
                u.pop("password", None)
        return jsonify({
            "categories": cats, "products": prods, "orders": ords,
            "admins": admins, "users": users,
        })
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── Settings ───────────────────────────────────
@bp.route("/api/admin/settings", methods=["PATCH"])
def api_admin_save_settings():
    d = request.json or {}
    # Only what the settings page edits. coop_settings also keeps the owner's
    # master password and the push key: writing those from here would let any
    # administrator make themselves the owner.
    foreign = [str(k)[:60] for k in d if not is_public_setting(str(k))]
    if foreign:
        return jsonify({"error": f"Эту настройку нельзя изменить здесь: {', '.join(foreign[:3])}"}), 400
    results = {}
    try:
        with get_db() as cur:
            for key, value in d.items():
                cur.execute(
                    """INSERT INTO coop_settings (key, value) VALUES (%s, %s)
                       ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""",
                    (key, str(value))
                )
                results[key] = value
    except Exception as e:
        print(f"Settings save error: {e}")
        return jsonify({"error": "Не удалось сохранить настройки"}), 500
    return jsonify(results)


# ── CRUD: categories ───────────────────────────
# Each category is a page of its own on the storefront: picture, slogan,
# "как это работает" text and the two shops its prices are compared with.
_CATEGORY_COLS = {'name', 'description', 'hero_image', 'slogan', 'intro', 'request_text',
                  'compare_label_1', 'compare_label_2', 'sort_order', 'accent_color', 'accent_strong'}


@bp.route("/api/admin/categories", methods=["POST"])
def api_add_category():
    d = request.json or {}
    try:
        with get_db() as cur:
            row = safe_insert(cur, 'coop_categories', _CATEGORY_COLS, {"name": "", "description": "", **d})
            result = _row_to_dict(row)
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/categories/<int:cid>", methods=["PATCH"])
def api_update_category(cid):
    d = request.json or {}
    for key in ("accent_color", "accent_strong"):
        value = d.get(key)
        if value not in (None, "") and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
            return jsonify({"error": "Цвет — в формате #RRGGBB"}), 400
    try:
        with get_db() as cur:
            row = safe_update(cur, 'coop_categories', _CATEGORY_COLS, d, 'id', cid)
            result = _row_to_dict(row)
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/categories/<int:cid>", methods=["DELETE"])
def api_delete_category(cid):
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_categories WHERE id = %s", (cid,))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── CRUD: subcategories ────────────────────────
_SUBCATEGORY_COLS = {'name', 'category_id', 'description', 'image', 'accent_color', 'slogan', 'sort_order', 'is_brand'}

@bp.route("/api/admin/subcategories", methods=["POST"])
def api_add_subcategory():
    d = request.json or {}
    try:
        with get_db() as cur:
            cur.execute("INSERT INTO coop_subcategories (name, category_id) VALUES (%s, %s) RETURNING *",
                        (d.get("name"), d.get("category_id")))
            row = cur.fetchone()
            # Everything else the form sent (description, slogan, picture,
            # colour, brand flag) used to be dropped until the first edit
            rest = {k: v for k, v in d.items() if k in _SUBCATEGORY_COLS and k not in ("name", "category_id")}
            if rest:
                row = safe_update(cur, 'coop_subcategories', _SUBCATEGORY_COLS, rest, 'id', row["id"]) or row
            result = _row_to_dict(row)
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/subcategories/<int:sid>", methods=["PATCH"])
def api_update_subcategory(sid):
    d = request.json or {}
    try:
        with get_db() as cur:
            row = safe_update(cur, 'coop_subcategories', _SUBCATEGORY_COLS, d, 'id', sid)
            result = _row_to_dict(row)
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/subcategories/<int:sid>", methods=["DELETE"])
def api_delete_subcategory(sid):
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_subcategories WHERE id = %s", (sid,))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── CRUD: products ─────────────────────────────
_PRODUCT_COLS = {'name', 'price', 'promo_price', 'compare_price_1', 'compare_price_2', 'purchase_price', 'description',
                 'category_id', 'subcategory_id', 'badge', 'image_url', 'is_available', 'is_adult',
                 'requires_variant', 'compare_shop_1', 'compare_shop_2', 'compare_url_1', 'compare_url_2'}


def _clean_compare_fields(d: dict):
    """Shop names as picked; links only to web pages (http/https)."""
    for k in ("compare_shop_1", "compare_shop_2"):
        if k in d:
            d[k] = str(d.get(k) or "").strip()[:100]
    for k in ("compare_url_1", "compare_url_2"):
        if k in d:
            url = str(d.get(k) or "").strip()[:1000]
            if url and not re.match(r"^https?://[^\s<>\"']+$", url, re.I):
                return f"Ссылка на магазин должна начинаться с http:// или https://"
            d[k] = url
    return None

# Empty price fields mean "no such price", not zero.
_OPTIONAL_PRICES = ('promo_price', 'compare_price_1', 'compare_price_2', 'purchase_price')


@bp.route("/api/admin/products", methods=["POST"])
def api_add_product():
    d = request.json or {}
    bad = _clean_compare_fields(d)
    if bad:
        return jsonify({"error": bad}), 400
    for k in _OPTIONAL_PRICES:
        if k in d and d[k] in ('', 0, '0'):
            d[k] = None
    try:
        with get_db() as cur:
            row = safe_insert(cur, 'coop_products', _PRODUCT_COLS, d)
            result = _row_to_dict(row)
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/products/<int:pid>", methods=["PATCH"])
def api_update_product(pid):
    d = request.json or {}
    bad = _clean_compare_fields(d)
    if bad:
        return jsonify({"error": bad}), 400
    for k in _OPTIONAL_PRICES:
        if k in d and d[k] in ('', 0, '0'):
            d[k] = None
    try:
        with get_db() as cur:
            row = safe_update(cur, 'coop_products', _PRODUCT_COLS, d, 'id', pid)
            if not row:
                cur.execute("SELECT * FROM coop_products WHERE id = %s", (pid,))
                row = cur.fetchone()
            result = _row_to_dict(row)
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/products/<int:pid>", methods=["DELETE"])
def api_delete_product(pid):
    try:
        with get_db() as cur:
            cur.execute("SELECT image_url FROM coop_products WHERE id = %s", (pid,))
            prod = cur.fetchone()
            urls_to_delete = []
            if prod and prod.get("image_url"):
                urls_to_delete.append(prod["image_url"])
            cur.execute("SELECT url FROM coop_product_images WHERE product_id = %s", (pid,))
            for row in (cur.fetchall() or []):
                if row.get("url"):
                    urls_to_delete.append(row["url"])
            cur.execute("DELETE FROM coop_products WHERE id = %s", (pid,))
            delete_unused_uploads(cur, urls_to_delete)
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── CRUD: product images ──────────────────────
@bp.route("/api/admin/products/<int:pid>/images")
def api_get_product_images(pid):
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_product_images WHERE product_id = %s ORDER BY sort_order ASC, id ASC", (pid,))
            return jsonify(_rows_to_list(cur.fetchall()))
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/products/<int:pid>/images", methods=["POST"])
def api_add_product_image(pid):
    try:
        d = request.json or {}
        url = d.get("url", "")
        is_main = d.get("is_main", False)
        if not is_picture_url(url):
            return jsonify({"error": "Нужна загруженная картинка или ссылка https://"}), 400
        with get_db() as cur:
            cur.execute("SELECT COUNT(*) as cnt FROM coop_product_images WHERE product_id = %s", (pid,))
            cnt = cur.fetchone()["cnt"]
            if cnt >= 7:
                return jsonify({"error": "Максимум 7 фото на товар"}), 400
            # The first photo of a product without a main one becomes it: a new
            # product, or one whose photos were all deleted. Once a star is set,
            # later photos leave it where the admin put it.
            cur.execute("SELECT 1 FROM coop_product_images WHERE product_id = %s AND is_main LIMIT 1", (pid,))
            if not cur.fetchone():
                is_main = True
            if is_main:
                cur.execute("UPDATE coop_product_images SET is_main = FALSE WHERE product_id = %s", (pid,))
            cur.execute(
                "INSERT INTO coop_product_images (product_id, url, is_main, sort_order) VALUES (%s, %s, %s, %s) RETURNING *",
                (pid, url, is_main, cnt)
            )
            img = _row_to_dict(cur.fetchone())
            if is_main:
                cur.execute("UPDATE coop_products SET image_url = %s WHERE id = %s", (url, pid))
        return jsonify(img)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/product-images/<int:img_id>/set-main", methods=["POST"])
def api_set_main_image(img_id):
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_product_images WHERE id = %s", (img_id,))
            img = cur.fetchone()
            if not img:
                return jsonify({"error": "Image not found"}), 404
            pid = img["product_id"]
            cur.execute("UPDATE coop_product_images SET is_main = FALSE WHERE product_id = %s", (pid,))
            cur.execute("UPDATE coop_product_images SET is_main = TRUE WHERE id = %s", (img_id,))
            cur.execute("UPDATE coop_products SET image_url = %s WHERE id = %s", (img["url"], pid))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/product-images/<int:img_id>", methods=["DELETE"])
def api_delete_product_image(img_id):
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_product_images WHERE id = %s", (img_id,))
            img = cur.fetchone()
            if not img:
                return jsonify({"error": "Not found"}), 404
            url = img.get("url", "")
            was_main = img.get("is_main", False)
            pid = img["product_id"]
            cur.execute("DELETE FROM coop_product_images WHERE id = %s", (img_id,))
            if was_main:
                cur.execute("SELECT * FROM coop_product_images WHERE product_id = %s ORDER BY sort_order ASC, id ASC LIMIT 1", (pid,))
                nxt = cur.fetchone()
                if nxt:
                    cur.execute("UPDATE coop_product_images SET is_main = TRUE WHERE id = %s", (nxt["id"],))
                    cur.execute("UPDATE coop_products SET image_url = %s WHERE id = %s", (nxt["url"], pid))
                else:
                    cur.execute("UPDATE coop_products SET image_url = NULL WHERE id = %s", (pid,))
            delete_unused_uploads(cur, [url])
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── CRUD: orders ───────────────────────────────


# ── CRUD: admins ───────────────────────────────
@bp.route("/api/admin/admins", methods=["POST"])
def api_add_admin():
    if not audit.is_owner():
        return jsonify({"error": "Добавлять администраторов может только владелец"}), 403
    d = request.json or {}
    pw = str(d.get("password") or "").strip()
    if not str(d.get("username") or "").strip() or len(pw) < 12:
        return jsonify({"error": "Укажите логин и пароль не короче 12 символов"}), 400
    try:
        pw_hashed = hash_password(pw)
        with get_db() as cur:
            cur.execute("INSERT INTO coop_admins (username, display_name, password) VALUES (%s, %s, %s) RETURNING *",
                        (d.get("username", ""), d.get("display_name", ""), pw_hashed))
            result = _row_to_dict(cur.fetchone())
        return jsonify(result)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/admins/<int:aid>", methods=["DELETE"])
def api_delete_admin(aid):
    if not audit.is_owner():
        return jsonify({"error": "Удалять администраторов может только владелец"}), 403
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_admins WHERE id = %s", (aid,))
            cur.execute("UPDATE ref_admin_sessions SET revoked_at = NOW() WHERE admin_id = %s AND revoked_at IS NULL", (aid,))
        forget_admin_sessions()  # this worker ends their sessions at once
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── CRUD: users ────────────────────────────────


@bp.route("/api/admin/users")
def api_get_users():
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_users ORDER BY created_at DESC")
            users = _rows_to_list(cur.fetchall())
            for u in users:
                u.pop("password", None)
        return jsonify(users)
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/users/<int:uid>", methods=["DELETE"])
def api_delete_user(uid):
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_users WHERE id = %s", (uid,))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/users/<int:uid>/block", methods=["PATCH"])
def api_block_user(uid):
    try:
        with get_db() as cur:
            cur.execute("UPDATE coop_users SET is_blocked = TRUE WHERE id = %s", (uid,))
            cur.execute("SELECT full_name, email FROM coop_users WHERE id = %s LIMIT 1", (uid,))
            u = cur.fetchone()
        # Cut the block through to any live session in this worker at once.
        invalidate_user_tokens(uid)
        if u and u.get("email"):
            email_user_blocked(u["full_name"], u["email"])
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/users/<int:uid>/unblock", methods=["PATCH"])
def api_unblock_user(uid):
    try:
        with get_db() as cur:
            cur.execute("UPDATE coop_users SET is_blocked = FALSE WHERE id = %s", (uid,))
        invalidate_user_tokens(uid)
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── Reviews ────────────────────────────────────
@bp.route("/api/admin/reviews/<int:rid>", methods=["DELETE"])
def api_delete_review(rid):
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_reviews WHERE id = %s", (rid,))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/reviews/<int:rid>", methods=["PATCH"])
def api_update_review_category(rid):
    """Which category page shows the review. Empty means none of them."""
    raw = (request.json or {}).get("category_id")
    try:
        cid = int(raw) if raw not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        return jsonify({"error": "Некорректная категория"}), 400
    try:
        with get_db() as cur:
            cur.execute("UPDATE coop_reviews SET category_id = %s WHERE id = %s RETURNING *", (cid, rid))
            row = cur.fetchone()
        if not row:
            return jsonify({"error": "Отзыв не найден"}), 404
        return jsonify(_row_to_dict(row))
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── Subscriptions ──────────────────────────────


# ── File upload (with malware validation) ─────
@bp.route("/api/admin/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "No file"}), 400
    f = request.files["file"]
    # Validate file (extension, magic bytes, SVG script check)
    is_valid, err_msg = validate_upload(f)
    if not is_valid:
        return jsonify({"error": err_msg}), 400
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else "bin"
    prefix = sanitize_string(request.form.get("prefix", "file"), 50)
    prefix = prefix.replace('/', '_').replace('\\', '_').replace('..', '_')
    old_url = request.form.get("old_url", "")
    # Milliseconds alone collide when several photos go up at once
    stamp = f"{int(time.time() * 1000)}{secrets.token_hex(3)}"
    # A product photo can be cut out of its background: a transparent PNG
    remove_bg = request.form.get("remove_bg") in ("1", "true", "yes") and ext in ("jpg", "jpeg", "png", "webp")
    processed = None
    if remove_bg:
        try:
            from ..imaging import remove_background
            processed = remove_background(f.read())
        except Exception as e:
            print(f"[admin upload] background removal failed: {e}")
            f.seek(0)
            processed = None
    if processed is not None:
        filename = f"{prefix}_{stamp}_nobg.png"
        with open(os.path.join(UPLOAD_DIR, filename), "wb") as out:
            out.write(processed)
    else:
        filename = f"{prefix}_{stamp}.{ext}"
        f.save(os.path.join(UPLOAD_DIR, filename))
    public_url = f"/uploads/{filename}"
    if old_url and old_url.startswith("/uploads/") and '..' not in old_url:
        old_path = os.path.join(UPLOAD_DIR, os.path.basename(old_url.replace("/uploads/", "")))
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except:
                pass
    return jsonify({"url": public_url, "background_removed": processed is not None,
                    **({"warning": "Фон убрать не удалось — фото сохранено как есть"} if remove_bg and processed is None else {})})


@bp.route("/api/admin/products/<int:pid>/images.zip")
def api_product_images_zip(pid):
    """Every photo of a product in one archive (the transparent PNGs)."""
    import io
    import zipfile
    from flask import send_file
    with get_db() as cur:
        cur.execute("SELECT name FROM coop_products WHERE id = %s", (pid,))
        prod = cur.fetchone()
        if not prod:
            return jsonify({"error": "Товар не найден"}), 404
        cur.execute("SELECT url FROM coop_product_images WHERE product_id = %s ORDER BY sort_order, id", (pid,))
        urls = [r["url"] for r in cur.fetchall()]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, url in enumerate(urls, start=1):
            if not url or not url.startswith("/uploads/") or ".." in url:
                continue
            path = os.path.join(UPLOAD_DIR, os.path.basename(url))
            if os.path.exists(path):
                z.write(path, f"{pid}_{i}{os.path.splitext(path)[1]}")
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=f"product_{pid}_photos.zip")


# ── Forum moderation ──────────────────────────

@bp.route("/api/admin/forums")
def api_admin_forums():
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_forums ORDER BY id ASC")
            forums = _rows_to_list(cur.fetchall())
            for f in forums:
                cur.execute("SELECT COUNT(*) as cnt FROM coop_forum_posts WHERE forum_id = %s", (f['id'],))
                r = cur.fetchone()
                f['post_count'] = r['cnt'] if r else 0
        return jsonify(forums or [])
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/forums/<int:fid>/posts")
def api_admin_forum_posts(fid):
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_forum_posts WHERE forum_id = %s ORDER BY created_at DESC LIMIT 200", (fid,))
            posts = _rows_to_list(cur.fetchall())
        return jsonify(posts or [])
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/forums/posts/<int:pid>", methods=["DELETE"])
def api_admin_delete_forum_post(pid):
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_forum_posts WHERE id = %s", (pid,))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


@bp.route("/api/admin/forums/<int:fid>", methods=["DELETE"])
def api_admin_delete_forum(fid):
    try:
        with get_db() as cur:
            cur.execute("DELETE FROM coop_forums WHERE id = %s", (fid,))
        return jsonify({"ok": True})
    except Exception as e:
        print(f"[app/routes/admin.py] {request.method} {request.path}: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── Payment Templates ─────────────────────────


