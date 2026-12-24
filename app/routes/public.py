"""
Public API routes — no admin auth required.
Covers: /api/login, /api/user, /api/forgot-password, /api/reset-password,
        /api/upload, /api/reviews, /api/settings, /api/subcategories, /api/forums
"""

import re
import json
import secrets

from flask import Blueprint, request, jsonify

from ..db import get_db, _row_to_dict, _rows_to_list
from ..utils import login_wait, login_result, upload_quota_left, rate_limited, rate_limited_auth, check_brute_force, record_login_fail, record_login_success, hash_password, verify_password, sanitize_string, validate_upload, sanitize_image_urls, public_name
from ..auth import create_user_token, require_auth, require_owner_of, require_self, claimed_user_id, invalidate_user_tokens
from ..email_service import email_forgot_password
from ..config import UPLOAD_DIR

import os
import time

bp = Blueprint('public', __name__)


# ── File upload for signed-in buyers (photos in reviews and chats) ──
@bp.route("/api/upload", methods=["POST"])
def api_public_upload():
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    # Identity comes from the signed token — a user_id in the form body is not
    # proof of anything and used to let anonymous callers upload.
    uid, err = require_auth()
    if err:
        return err
    try:
        with get_db() as cur:
            cur.execute("SELECT id, is_blocked FROM coop_users WHERE id = %s", (uid,))
            u = cur.fetchone()
            if not u:
                return jsonify({"error": "Пользователь не найден"}), 401
            if u.get("is_blocked"):
                return jsonify({"error": "Аккаунт заблокирован"}), 403
    except Exception:
        return jsonify({"error": "Неверный пользователь"}), 401

    if "file" not in request.files:
        return jsonify({"error": "No file"}), 400
    f = request.files["file"]
    is_valid, err_msg = validate_upload(f)
    if not is_valid:
        return jsonify({"error": err_msg}), 400
    f.seek(0, 2)
    size = f.tell()
    f.seek(0)
    if size > upload_quota_left(UPLOAD_DIR, uid):
        return jsonify({"error": "На сегодня лимит загрузок исчерпан. Попробуйте завтра."}), 429
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else "bin"
    prefix = sanitize_string(request.form.get("prefix", "file"), 50)
    prefix = prefix.replace('/', '_').replace('\\', '_').replace('..', '_')
    # Force user prefix so uploaded files are traceable
    prefix = f"u{uid}_{prefix}"
    old_url = request.form.get("old_url", "")
    # Random, not a timestamp: a photo from a private chat must not be guessable
    filename = f"{prefix}_{secrets.token_urlsafe(16)}.{ext}"
    filepath = os.path.join(UPLOAD_DIR, filename)
    f.save(filepath)
    public_url = f"/uploads/{filename}"
    # Allow user to delete only their own files (matching u{uid}_ prefix)
    if old_url and old_url.startswith("/uploads/") and '..' not in old_url:
        old_basename = os.path.basename(old_url.replace("/uploads/", ""))
        if old_basename.startswith(f"u{uid}_"):
            old_path = os.path.join(UPLOAD_DIR, old_basename)
            if os.path.exists(old_path):
                try:
                    os.remove(old_path)
                except Exception:
                    pass
    return jsonify({"url": public_url})


# ── Main data endpoint ─────────────────────────


@bp.route("/api/login", methods=["POST"])
def api_login():
    if rate_limited_auth():
        return jsonify({"error": "Слишком много попыток. Подождите минуту."}), 429
    if check_brute_force():
        return jsonify({"error": "IP заблокирован на 5 минут из-за множества неудачных попыток входа."}), 429
    d = request.json or {}
    # Email is the primary identifier. Legacy "phone" key is accepted as a
    # fallback so cached clients that still send phone keep working until the
    # next page refresh.
    email = sanitize_string(d.get("email") or "", 255).lower().strip()
    legacy_phone = sanitize_string(d.get("phone") or "", 50)
    password = (d.get("password") or "").strip()
    if (not email and not legacy_phone) or not password:
        return jsonify({"error": "Заполните все поля"}), 400
    try:
        with get_db() as cur:
            guard = f"user:{email or legacy_phone}"
            wait = login_wait(cur, guard)
            if wait:
                return jsonify({"error": f"Слишком много неверных паролей. Попробуйте через {wait} с. или восстановите пароль."}), 429
            user = None
            if email:
                cur.execute("SELECT * FROM coop_users WHERE LOWER(email) = %s LIMIT 1", (email,))
                user = cur.fetchone()
            if not user and legacy_phone:
                # Legacy fallback: allow phone-based login for one release cycle.
                cur.execute("SELECT * FROM coop_users WHERE phone = %s LIMIT 1", (legacy_phone,))
                user = cur.fetchone()
            if not user:
                record_login_fail()
                login_result(cur, guard, False)
                return jsonify({"error": "Неверный email или пароль"}), 401
            stored_pw = user.get("password", "")
            if not verify_password(password, stored_pw):
                record_login_fail()
                login_result(cur, guard, False)
                return jsonify({"error": "Неверный email или пароль"}), 401
            # Auto-upgrade legacy SHA-256 hash to bcrypt
            if not stored_pw.startswith('$2b$') and not stored_pw.startswith('$2a$'):
                cur.execute("UPDATE coop_users SET password = %s WHERE id = %s", (hash_password(password), user['id']))
            user = _row_to_dict(user)
            if user.get("is_blocked"):
                return jsonify({"error": "Аккаунт заблокирован. Напишите нам — разберёмся."}), 403
            user.pop("password", None)
            record_login_success()
            login_result(cur, guard, True)
            return jsonify({"user": user, "token": create_user_token(user["id"])})
    except Exception as e:
        return jsonify({"error": "Ошибка входа"}), 500


@bp.route("/api/user/<int:user_id>")
def api_get_user(user_id):
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    err = require_self(user_id)
    if err:
        return err
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_users WHERE id = %s LIMIT 1", (user_id,))
            user = cur.fetchone()
        if not user:
            return jsonify({"error": "Пользователь не найден"}), 404
        user = _row_to_dict(user)
        user.pop("password", None)
        return jsonify({"user": user})
    except:
        return jsonify({"error": "Ошибка получения статистики"}), 500


@bp.route("/api/user/<int:user_id>", methods=["PATCH"])
def api_update_user(user_id):
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    err = require_owner_of(user_id)
    if err:
        return err
    d = request.json or {}
    allowed = {"full_name", "phone", "address", "telegram_username", "password", "email"}
    updates = {}
    for k in allowed:
        if k in d:
            v = (d[k] or "").strip()
            if k == "password":
                if v and len(v) < 6:
                    return jsonify({"error": "Пароль — минимум 6 символов"}), 400
                if v:
                    if len(v) > 200:
                        return jsonify({"error": "Слишком длинный пароль"}), 400
                    updates["password"] = hash_password(v)
            elif k == "email":
                updates[k] = v[:255].lower()
            else:
                updates[k] = v[:500]  # React escapes on output; escaping here would compound on every save
    if not updates:
        return jsonify({"error": "Нечего обновлять"}), 400
    try:
        with get_db() as cur:
            cur.execute("SELECT email, password FROM coop_users WHERE id = %s LIMIT 1", (user_id,))
            current = cur.fetchone() or {}
    except Exception:
        return jsonify({"error": "Ошибка обновления"}), 500
    if "email" in updates and updates["email"] == (current.get("email") or "").strip().lower():
        updates.pop("email")  # unchanged
    # Email and password are how the account is recovered: changing them needs
    # the current password, so a stolen session can't turn into a stolen account.
    if ("password" in updates or "email" in updates) and current.get("password"):
        if rate_limited(6, "current-password"):
            return jsonify({"error": "Слишком много попыток. Подождите минуту."}), 429
        if not verify_password((d.get("current_password") or "").strip(), current["password"]):
            return jsonify({"error": "Введите текущий пароль, чтобы сменить email или пароль", "need_current_password": True}), 403
    if "email" in updates:
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", updates["email"]):
            return jsonify({"error": "Проверьте email"}), 400
        try:
            with get_db() as cur:
                cur.execute("SELECT 1 FROM coop_users WHERE LOWER(email) = %s AND id <> %s LIMIT 1", (updates["email"], user_id))
                if cur.fetchone():
                    return jsonify({"error": "Этот email уже занят"}), 409
        except Exception:
            return jsonify({"error": "Ошибка обновления"}), 500
    if not updates:
        return jsonify({"error": "Нечего обновлять"}), 400
    password_changed = "password" in updates
    try:
        with get_db() as cur:
            from ..utils import safe_update
            row = safe_update(cur, 'coop_users', allowed, updates, 'id', user_id)
            user = _row_to_dict(row)
            if user:
                user.pop("password", None)
            # If address changed, ensure local forum exists for the new address
            if password_changed:
                # Kills every token issued before now — including any an
                # attacker may be holding, which is the point of the change.
                cur.execute(
                    "UPDATE coop_users SET password_changed_at = date_trunc('second', NOW()) WHERE id = %s",
                    (user_id,)
                )
        if password_changed:
            invalidate_user_tokens(user_id)
            # Keep the caller signed in with a token minted after the change.
            return jsonify({"user": user, "token": create_user_token(user_id)})
        return jsonify({"user": user})
    except Exception as e:
        return jsonify({"error": "Ошибка обновления"}), 500


@bp.route("/api/forgot-password", methods=["POST"])
def api_forgot_password():
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    d = request.json or {}
    email = (d.get("email") or "").strip().lower()
    if not email:
        return jsonify({"error": "Укажите email"}), 400
    # Always respond with the same success message regardless of whether the
    # email is registered — this avoids user enumeration and matches what
    # users report as "не работало": they'd see a 404 for typos / case
    # mismatches and assume the feature is broken.
    generic_ok = jsonify({
        "success": True,
        "message": "Если такой email зарегистрирован, мы отправили на него ссылку для сброса пароля."
    })
    try:
        with get_db() as cur:
            cur.execute(
                "SELECT id, full_name, email FROM coop_users WHERE LOWER(email) = %s LIMIT 1",
                (email,)
            )
            user = cur.fetchone()
            if not user:
                return generic_ok
            # One letter per account every 2 minutes, at most 5 an hour: the
            # form can't be used to flood somebody's inbox (per-IP limits
            # don't stop that). The answer stays the same either way.
            cur.execute(
                """SELECT COUNT(*) FILTER (WHERE created_at > NOW() - INTERVAL '2 minutes') AS recent,
                          COUNT(*) AS hour
                   FROM coop_password_reset_tokens
                   WHERE user_id = %s AND created_at > NOW() - INTERVAL '1 hour'""",
                (user['id'],)
            )
            sent = cur.fetchone() or {}
            if (sent.get("recent") or 0) > 0 or (sent.get("hour") or 0) >= 5:
                return generic_ok
            token = secrets.token_urlsafe(48)
            cur.execute(
                "INSERT INTO coop_password_reset_tokens (user_id, token, expires_at) VALUES (%s, %s, NOW() + INTERVAL '1 hour')",
                (user['id'], token)
            )
        from ..config import SITE_DOMAIN
        reset_url = f"{SITE_DOMAIN}/?reset_token={token}"
        try:
            email_forgot_password(user.get("full_name", "") or "", user.get("email") or email, reset_url)
        except Exception as mail_err:
            # Make the real reason visible in the server logs instead of the
            # silent "Ошибка сервера" 500 the user sees in the browser.
            print(f"[/api/forgot-password] email send failed for {email}: {mail_err}")
        return generic_ok
    except Exception as e:
        print(f"[/api/forgot-password] db error: {e}")
        return generic_ok


@bp.route("/api/reset-password", methods=["POST"])
def api_reset_password():
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    d = request.json or {}
    token = (d.get("token") or "").strip()
    new_password = (d.get("new_password") or "").strip()
    if not token or not new_password:
        return jsonify({"error": "Токен и новый пароль обязательны"}), 400
    if len(new_password) < 6:
        return jsonify({"error": "Пароль минимум 6 символов"}), 400
    try:
        with get_db() as cur:
            cur.execute(
                "SELECT * FROM coop_password_reset_tokens WHERE token = %s AND used = FALSE AND expires_at > NOW() LIMIT 1",
                (token,)
            )
            reset = cur.fetchone()
            if not reset:
                return jsonify({"error": "Ссылка устарела или уже использована. Запросите новую."}), 400
            cur.execute(
                "UPDATE coop_users SET password = %s, password_changed_at = date_trunc('second', NOW()) WHERE id = %s",
                (hash_password(new_password), reset['user_id'])
            )
            cur.execute("UPDATE coop_password_reset_tokens SET used = TRUE WHERE id = %s", (reset['id'],))
        # A reset is how someone recovers a compromised account — every
        # existing session must die with it.
        invalidate_user_tokens(reset['user_id'])
        return jsonify({"success": True, "message": "Пароль успешно изменён"})
    except Exception as e:
        print(f"[/api/reset-password] error: {e}")
        return jsonify({"error": "Ошибка сервера"}), 500


# ── Reviews ────────────────────────────────────
_REVIEW_SELECT = """
    SELECT r.id, r.user_id, r.user_name, r.text, r.rating, r.images, r.category_id, r.product_id,
           COALESCE(r.verified, FALSE) AS verified, r.created_at,
           COALESCE(u.avatar_url, '') AS avatar_url, p.name AS product_name, p.image_url AS product_image
    FROM coop_reviews r
    LEFT JOIN coop_users u ON u.id = r.user_id
    LEFT JOIN coop_products p ON p.id = r.product_id
"""


def _review_filters():
    """WHERE parts for ?category_id, ?product_id, ?rating and ?photos=1."""
    where, args = [], []
    cid = request.args.get("category_id", type=int)
    pid = request.args.get("product_id", type=int)
    rating = request.args.get("rating", type=int)
    if pid:
        where.append("r.product_id = %s"); args.append(pid)
    elif cid:
        where.append("r.category_id = %s"); args.append(cid)
    if rating and 1 <= rating <= 5:
        where.append("r.rating = %s"); args.append(rating)
    if request.args.get("photos") == "1":
        where.append("COALESCE(r.images, '[]') NOT IN ('', '[]')")
    return (" WHERE " + " AND ".join(where)) if where else "", args


def _public_reviews(rows):
    for r in rows or []:
        r["user_name"] = public_name(r.get("user_name") or "")
    return rows or []


@bp.route("/api/reviews")
def api_get_reviews():
    """The latest reviews (a category's, a product's or all), newest first."""
    try:
        where, args = _review_filters()
        limit = min(100, max(1, request.args.get("limit", 50, type=int)))
        with get_db() as cur:
            cur.execute(_REVIEW_SELECT + where + " ORDER BY r.created_at DESC LIMIT %s", (*args, limit))
            reviews = _rows_to_list(cur.fetchall())
        return jsonify(_public_reviews(reviews))
    except Exception as e:
        print(f"[/api/reviews] {e}")
        return jsonify({"error": "Ошибка получения отзывов"}), 500


@bp.route("/api/reviews/list")
def api_reviews_list():
    """All reviews page by page, like a marketplace's: the summary (average,
    count, how many of each star) and the items with sorting and filters."""
    try:
        where, args = _review_filters()
        sort = request.args.get("sort", "new")
        order = {"high": "r.rating DESC, r.created_at DESC", "low": "r.rating ASC, r.created_at DESC"}.get(sort, "r.created_at DESC")
        limit = min(50, max(1, request.args.get("limit", 20, type=int)))
        offset = max(0, request.args.get("offset", 0, type=int))
        with get_db() as cur:
            cur.execute(_REVIEW_SELECT + where + f" ORDER BY {order} LIMIT %s OFFSET %s", (*args, limit, offset))
            items = _rows_to_list(cur.fetchall())
            cur.execute("SELECT COUNT(*) AS n FROM coop_reviews r" + where, tuple(args))
            total = cur.fetchone()["n"]
            # The summary ignores the star and photo filters: it describes the whole set
            base_where, base_args = [], []
            pid = request.args.get("product_id", type=int)
            cid = request.args.get("category_id", type=int)
            if pid:
                base_where.append("product_id = %s"); base_args.append(pid)
            elif cid:
                base_where.append("category_id = %s"); base_args.append(cid)
            bw = (" WHERE " + " AND ".join(base_where)) if base_where else ""
            cur.execute("SELECT rating, COUNT(*) AS n FROM coop_reviews" + bw + " GROUP BY rating", tuple(base_args))
            by_star = {str(k): 0 for k in range(1, 6)}
            count, sum_ = 0, 0
            for row in cur.fetchall():
                by_star[str(row["rating"])] = row["n"]
                count += row["n"]; sum_ += row["rating"] * row["n"]
            cur.execute("SELECT COUNT(*) AS n FROM coop_reviews" + bw + (" AND " if bw else " WHERE ") +
                        "COALESCE(images, '[]') NOT IN ('', '[]')", tuple(base_args))
            with_photos = cur.fetchone()["n"]
        return jsonify({
            "items": _public_reviews(items), "total": total,
            "summary": {"avg": round(sum_ / count, 1) if count else None, "count": count,
                        "by_star": by_star, "with_photos": with_photos},
        })
    except Exception as e:
        print(f"[/api/reviews/list] {e}")
        return jsonify({"error": "Ошибка получения отзывов"}), 500


@bp.route("/api/reviews", methods=["POST"])
def api_add_review():
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    d = request.json or {}
    user_id, auth_err = claimed_user_id(d.get("user_id"))
    if auth_err:
        return auth_err
    text = sanitize_string(d.get("text") or "", 2000)
    rating = min(5, max(1, int(d.get("rating", 5))))
    images = sanitize_image_urls(d.get("images"))
    try:
        category_id = int(d["category_id"]) if d.get("category_id") else None
    except (TypeError, ValueError):
        category_id = None
    try:
        product_id = int(d["product_id"]) if d.get("product_id") else None
    except (TypeError, ValueError):
        product_id = None
    if not user_id or not text:
        return jsonify({"error": "Заполните текст отзыва"}), 400
    try:
        with get_db() as cur:
            cur.execute("SELECT full_name FROM coop_users WHERE id = %s LIMIT 1", (user_id,))
            u = cur.fetchone()
            user_name = u["full_name"] if u else ""
            verified = False
            if product_id:
                cur.execute("SELECT category_id FROM coop_products WHERE id = %s", (product_id,))
                prow = cur.fetchone()
                if not prow:
                    return jsonify({"error": "Товар не найден"}), 404
                category_id = prow["category_id"]
                # «Купил на RefSale»: a delivered order of this buyer holds the product
                cur.execute(
                    """SELECT 1 FROM coop_orders WHERE user_id = %s AND status = 'done'
                       AND items::jsonb @> %s::jsonb LIMIT 1""",
                    (user_id, json.dumps([{"id": product_id}])),
                )
                verified = bool(cur.fetchone())
            cur.execute(
                "INSERT INTO coop_reviews (user_id, user_name, text, rating, images, category_id, product_id, verified) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (user_id, user_name, text, rating, images, category_id, product_id, verified)
            )
            rid = cur.fetchone()["id"]
            cur.execute(_REVIEW_SELECT + " WHERE r.id = %s", (rid,))
            result = _public_reviews([_row_to_dict(cur.fetchone())])[0]
        return jsonify(result)
    except Exception as e:
        print(f"⚠️ Review error: {e}")
        return jsonify({"error": "Ошибка добавления отзыва"}), 500


# ── Misc ───────────────────────────────────────


# What the site shows and the admin's settings page edits. coop_settings also
# holds the master password, the push signing key and markups, so both the
# public read and the admin write go by this list, not by a list of exceptions.
_PUBLIC_SETTING = re.compile(
    r"contact_(label|phone|email|tg|wa|max)_[12]"
    r"|legal_(name|inn|ogrn|address|email|phone|hosting)"
    r"|about_(buyer|leader|supplier)_(title|text|short)"
    r"|faq_json|ref_promos_enabled|kokonkoop_enabled|poker_enabled"
)


def is_public_setting(key: str) -> bool:
    return bool(_PUBLIC_SETTING.fullmatch(key or ""))


@bp.route("/api/settings")
def api_settings():
    try:
        with get_db() as cur:
            cur.execute("SELECT key, value FROM coop_settings")
            rows = cur.fetchall()
        settings = {r["key"]: r["value"] for r in (rows or []) if is_public_setting(r["key"])}
        # Until it has a value of its own, the game follows the cooperative (kokonkoop.poker_enabled)
        if not (settings.get("poker_enabled") or "").strip():
            settings["poker_enabled"] = settings.get("kokonkoop_enabled") or "false"
        return jsonify(settings)
    except Exception as e:
        print(f"⚠️ Settings fetch error: {e}")
        return jsonify({"error": "Ошибка получения настроек"}), 500


@bp.route("/api/subcategories")
def api_get_subcategories():
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_subcategories ORDER BY name ASC")
            subs = _rows_to_list(cur.fetchall())
        return jsonify(subs or [])
    except:
        return jsonify({"error": "Ошибка получения подкатегорий"}), 500


# ── Forums ─────────────────────────────────────
@bp.route("/api/forums")
def api_forums():
    try:
        with get_db() as cur:
            cur.execute("SELECT * FROM coop_forums ORDER BY id ASC")
            forums = _rows_to_list(cur.fetchall())
        return jsonify(forums or [])
    except:
        return jsonify({"error": "Ошибка получения форумов"}), 500


@bp.route("/api/forums/<int:fid>/posts")
def api_forum_posts(fid):
    try:
        with get_db() as cur:
            cur.execute("""SELECT p.*, COALESCE(u.avatar_url, '') AS avatar_url
                           FROM coop_forum_posts p LEFT JOIN coop_users u ON u.id = p.user_id
                           WHERE p.forum_id = %s ORDER BY p.created_at DESC LIMIT 100""", (fid,))
            posts = _rows_to_list(cur.fetchall())
        for p in posts or []:
            if p.get("user_id"):
                p["user_name"] = public_name(p.get("user_name") or "")
        return jsonify(posts or [])
    except:
        return jsonify({"error": "Ошибка получения постов форума"}), 500


@bp.route("/api/forums/posts", methods=["POST"])
def api_create_forum_post():
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    d = request.json or {}
    forum_id = d.get("forum_id")
    user_id, auth_err = claimed_user_id(d.get("user_id"))
    if auth_err:
        return auth_err
    user_name = sanitize_string(d.get("user_name") or "", 200)
    text = sanitize_string(d.get("text") or "", 5000)
    # Photos need an upload, and uploads need an account, so a guest post
    # carries text only.
    images = sanitize_image_urls(d.get("images")) if user_id else "[]"
    if not forum_id or (not text and images == "[]"):
        return jsonify({"error": "Заполните текст сообщения"}), 400
    try:
        with get_db() as cur:
            if user_id:
                cur.execute("SELECT full_name FROM coop_users WHERE id = %s", (user_id,))
                user_name = public_name(((cur.fetchone() or {}).get("full_name")) or user_name)
            else:
                # Anyone can type any name here, "RefSale" included: mark it
                user_name = f"{user_name[:190] or 'Гость'} (гость)"
            cur.execute(
                "INSERT INTO coop_forum_posts (forum_id, user_id, user_name, text, images) VALUES (%s, %s, %s, %s, %s) RETURNING *",
                (forum_id, user_id, user_name, text, images)
            )
            result = _row_to_dict(cur.fetchone())
        return jsonify(result)
    except Exception as e:
        print(f"[/api/forums/posts] {e}")
        return jsonify({"error": "Ошибка создания поста"}), 500


# ── Subscriptions ──────────────────────────────


# ── Promo Code Validation ─────────────────────


