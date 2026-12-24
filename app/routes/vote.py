"""Vote for new products (/vote).

The admin uploads a supplier's price list; it turns into a list by category
that members scroll and mark what is worth bringing in. Members see only our
price: the supplier's price plus the category's markup (or the default one),
rounded to whole roubles — or a price the admin typed in by hand.
"""
import csv
import io

from flask import Blueprint, Response, jsonify, request

from ..auth import auth_user_id, require_auth
from ..db import get_db, _row_to_dict, _rows_to_list
from ..pricelist import parse_rows, read_table_file
from ..utils import rate_limited, sanitize_string

bp = Blueprint("vote", __name__)

_DEFAULTS = {
    "vote_enabled": "true",
    "vote_markup_default": "15",
    "vote_price_basis": "cash",
    "vote_title": "Голосование за новые товары",
    "vote_intro": "Отметьте, что стоит привезти. Позиции, за которые проголосует больше людей, появятся в каталоге.",
}
MAX_FILE = 15 * 1024 * 1024


def _settings(cur) -> dict:
    cur.execute("SELECT key, value FROM coop_settings WHERE key = ANY(%s)", (list(_DEFAULTS),))
    out = dict(_DEFAULTS)
    for r in cur.fetchall():
        if r["value"] is not None:
            out[r["key"]] = r["value"]
    return out


def _num(value):
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def our_price(item: dict, category_markup, settings: dict):
    """The price members see, or None while it is not known."""
    override = _num(item.get("price_override"))
    if override is not None:
        return round(override, 2)
    cash, cashless = _num(item.get("price_cash")), _num(item.get("price_cashless"))
    base = (cash if cash is not None else cashless) if settings.get("vote_price_basis") != "cashless" \
        else (cashless if cashless is not None else cash)
    if base is None:
        return None
    markup = _num(category_markup)
    if markup is None:
        markup = _num(settings.get("vote_markup_default")) or 0
    return float(round(base * (1 + markup / 100)))


def _load(cur, uid=None, include_hidden=False):
    settings = _settings(cur)
    cur.execute("SELECT * FROM ref_vote_categories ORDER BY sort_order, id")
    cats = _rows_to_list(cur.fetchall())
    cur.execute(
        f"""SELECT i.*, (SELECT COUNT(*) FROM ref_vote_votes v WHERE v.item_id = i.id) AS votes,
                   EXISTS (SELECT 1 FROM ref_vote_votes v WHERE v.item_id = i.id AND v.user_id = %s) AS voted
            FROM ref_vote_items i {'' if include_hidden else 'WHERE i.is_active'}
            ORDER BY i.sort_order, i.id""",
        (uid or 0,),
    )
    items = _rows_to_list(cur.fetchall())
    by_cat: dict = {}
    markups = {c["id"]: c.get("markup_percent") for c in cats}
    for it in items:
        it["price"] = our_price(it, markups.get(it["category_id"]), settings)
        by_cat.setdefault(it["category_id"], []).append(it)
    for c in cats:
        c["items"] = by_cat.get(c["id"], [])
    return settings, cats


# ── members ─────────────────────────────────────
@bp.route("/api/vote")
def api_vote():
    if rate_limited():
        return jsonify({"error": "rate limit"}), 429
    uid = auth_user_id()
    with get_db() as cur:
        settings, cats = _load(cur, uid)
    public = []
    for c in cats:
        if not c["items"]:
            continue
        public.append({"id": c["id"], "name": c["name"], "items": [{
            k: it.get(k) for k in ("id", "name", "brand", "box_weight", "packing", "price", "price_note", "votes", "voted")
        } for it in c["items"]]})
    return jsonify({
        "enabled": settings["vote_enabled"] == "true",
        "title": settings["vote_title"], "intro": settings["vote_intro"],
        "categories": public if settings["vote_enabled"] == "true" else [],
        "my_votes": sum(1 for c in public for it in c["items"] if it["voted"]),
    })


@bp.route("/api/vote/items/<int:item_id>", methods=["POST"])
def api_vote_toggle(item_id):
    uid, err = require_auth()
    if err:
        return err
    if rate_limited(limit=120, bucket="vote"):
        return jsonify({"error": "Слишком часто. Подождите минуту."}), 429
    with get_db() as cur:
        if _settings(cur)["vote_enabled"] != "true":
            return jsonify({"error": "Голосование сейчас закрыто"}), 403
        cur.execute("SELECT id FROM ref_vote_items WHERE id = %s AND is_active", (item_id,))
        if not cur.fetchone():
            return jsonify({"error": "Позиция не найдена"}), 404
        cur.execute("DELETE FROM ref_vote_votes WHERE item_id = %s AND user_id = %s RETURNING item_id", (item_id, uid))
        voted = cur.fetchone() is None
        if voted:
            cur.execute("INSERT INTO ref_vote_votes (item_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", (item_id, uid))
        cur.execute("SELECT COUNT(*) AS n FROM ref_vote_votes WHERE item_id = %s", (item_id,))
        n = cur.fetchone()["n"]
    return jsonify({"voted": voted, "votes": n})


# ── admin ───────────────────────────────────────
@bp.route("/api/admin/vote")
def api_admin_vote():
    with get_db() as cur:
        settings, cats = _load(cur, include_hidden=True)
        cur.execute("SELECT COUNT(DISTINCT user_id) AS n FROM ref_vote_votes")
        voters = cur.fetchone()["n"]
    return jsonify({"settings": settings, "categories": cats, "voters": voters})


@bp.route("/api/admin/vote/settings", methods=["PATCH"])
def api_admin_vote_settings():
    d = request.json or {}
    updates = {}
    if "enabled" in d:
        updates["vote_enabled"] = "true" if d.get("enabled") else "false"
    if "markup_default" in d:
        m = _num(d.get("markup_default"))
        if m is None or m < -100 or m > 1000:
            return jsonify({"error": "Наценка — число от −100 до 1000 %"}), 400
        updates["vote_markup_default"] = str(m)
    if "price_basis" in d:
        updates["vote_price_basis"] = "cashless" if d.get("price_basis") == "cashless" else "cash"
    if "title" in d:
        updates["vote_title"] = sanitize_string(d.get("title") or "", 200) or _DEFAULTS["vote_title"]
    if "intro" in d:
        updates["vote_intro"] = sanitize_string(d.get("intro") or "", 1000)
    with get_db() as cur:
        for k, v in updates.items():
            cur.execute("""INSERT INTO coop_settings (key, value) VALUES (%s, %s)
                           ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""", (k, v))
        settings = _settings(cur)
    return jsonify(settings)


# ── Loading a price list: check first, then apply ──
# The file is matched against what is already loaded:
#   • update — the same category, name, brand and packing (ignoring case,
#     quotes, «2,5»/«2.5», «гр»/«г»…): prices are refreshed, votes kept;
#   • maybe  — not the same, but very like an item that is not in the file
#     any more (renamed, «9 мм» added, the category renamed): the admin says
#     whether it is that item or a new one;
#   • new    — nothing like it.
# The check (…/import/preview) changes nothing; the admin's answers are sent
# with the file again to …/import, which works the same plan out and applies it.
MAYBE_FROM = 0.75      # how alike a row must be to be offered as «maybe»
SAME_BY_DEFAULT = 0.85  # and to be pre-selected as «the same item»


def _read_upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return None, (jsonify({"error": "Выберите файл"}), 400)
    data = f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        return None, (jsonify({"error": "Файл больше 15 МБ"}), 400)
    try:
        categories, items, skipped = parse_rows(read_table_file(f.filename, data))
    except ValueError as e:
        return None, (jsonify({"error": str(e)}), 400)
    except Exception as e:
        print(f"[vote import] {e}")
        return None, (jsonify({"error": "Не удалось прочитать файл. Проверьте, что это таблица Excel, Word или CSV."}), 400)
    if not items:
        return None, (jsonify({"error": "В файле не нашлось товаров. Нужна таблица с колонкой «Наименование»."}), 400)
    return (categories, items, skipped), None


def _existing(cur):
    cur.execute(
        """SELECT i.*, c.name AS category, c.markup_percent,
                  (SELECT COUNT(*) FROM ref_vote_votes v WHERE v.item_id = i.id) AS votes
           FROM ref_vote_items i LEFT JOIN ref_vote_categories c ON c.id = i.category_id
           ORDER BY i.id"""
    )
    return _rows_to_list(cur.fetchall())


def _brief(it: dict, settings: dict) -> dict:
    return {
        "id": it["id"], "name": it["name"], "brand": it["brand"], "packing": it["packing"],
        "box_weight": it["box_weight"], "category": it.get("category") or "",
        "price_cash": it.get("price_cash"), "price_cashless": it.get("price_cashless"),
        "price_override": it.get("price_override"), "price": our_price(it, it.get("markup_percent"), settings),
        "votes": int(it.get("votes") or 0), "is_active": bool(it.get("is_active")),
    }


def _plan(cur, items):
    """For every row of the file: update / maybe / new, with the matches."""
    from ..pricelist import norm, similarity

    settings = _settings(cur)
    existing = _existing(cur)
    cur.execute("SELECT name, markup_percent FROM ref_vote_categories")
    markups = {norm(r["name"]): r["markup_percent"] for r in cur.fetchall()}

    def key(x):
        return (norm(x.get("category")), norm(x.get("name")), norm(x.get("brand")), norm(x.get("packing")))

    by_key: dict = {}
    for it in existing:
        by_key.setdefault(key(it), []).append(it)
    rows, taken = [], set()
    for i, it in enumerate(items):
        row = {"i": i, **{k: it[k] for k in ("category", "name", "brand", "box_weight", "packing",
                                              "price_cash", "price_cashless", "price_note")}}
        row["new_price"] = our_price(it, markups.get(norm(it["category"])), settings)
        match = next((e for e in by_key.get(key(it), []) if e["id"] not in taken), None)
        if match:
            taken.add(match["id"])
            row["status"] = "update"
            row["match"] = _brief(match, settings)
            if match.get("price_override") is not None:
                row["new_price"] = float(match["price_override"])
        rows.append(row)
    # Rows without their item: the closest one among items the file no longer has
    left = [e for e in existing if e["id"] not in taken]
    for row in rows:
        if row.get("status"):
            continue
        scored = sorted(((similarity(row, e), e) for e in left), key=lambda x: -x[0])
        candidates = [(sc, e) for sc, e in scored[:3] if sc >= MAYBE_FROM]
        if candidates:
            row["status"] = "maybe"
            row["candidates"] = [{**_brief(e, settings), "score": sc} for sc, e in candidates]
            best_score, best = candidates[0]
            same_brand = norm(best["brand"]) == norm(row["brand"]) or not norm(best["brand"]) or not norm(row["brand"])
            row["default"] = best["id"] if best_score >= SAME_BY_DEFAULT and same_brand else 0
        else:
            row["status"] = "new"
    suggested = {c["id"] for r in rows for c in r.get("candidates", [])}
    missing = [_brief(e, settings) for e in left if e.get("is_active") and e["id"] not in suggested]
    known = {norm(c) for c in markups}
    return rows, missing, known


@bp.route("/api/admin/vote/import/preview", methods=["POST"])
def api_admin_vote_import_preview():
    """What loading this file would do. Changes nothing."""
    parsed, err = _read_upload()
    if err:
        return err
    categories, items, skipped = parsed
    with get_db() as cur:
        rows, missing, known = _plan(cur, items)
    from ..pricelist import norm
    return jsonify({
        "rows": rows, "missing": missing, "skipped": skipped,
        "new_categories": [c for c in categories if norm(c) not in known],
        "counts": {s: sum(1 for r in rows if r["status"] == s) for s in ("update", "maybe", "new")},
    })


@bp.route("/api/admin/vote/import", methods=["POST"])
def api_admin_vote_import():
    """Loads the file. decisions: {row index: item id this row is, or 0 for a
    new item} for the «maybe» rows; rows without an answer take the default."""
    import json as _json
    from ..pricelist import norm

    parsed, err = _read_upload()
    if err:
        return err
    categories, items, skipped = parsed
    hide_missing = request.form.get("hide_missing") in ("1", "true")
    try:
        decisions = {int(k): int(v or 0) for k, v in _json.loads(request.form.get("decisions") or "{}").items()}
    except (ValueError, TypeError, AttributeError):
        return jsonify({"error": "Некорректные ответы по спорным позициям"}), 400
    added = updated = merged = 0
    with get_db() as cur:
        rows, _missing, _known = _plan(cur, items)
        # Categories by their normalised name: «Пицца "Zotman"» is «Пицца «Zotman»»
        cur.execute("SELECT id, name FROM ref_vote_categories")
        cat_by_norm = {norm(r["name"]): r["id"] for r in cur.fetchall()}
        cur.execute("SELECT COALESCE(MAX(sort_order), 0) AS m FROM ref_vote_categories")
        next_cat = cur.fetchone()["m"]
        for name in categories:
            if norm(name) not in cat_by_norm:
                next_cat += 1
                cur.execute("INSERT INTO ref_vote_categories (name, sort_order) VALUES (%s, %s) RETURNING id",
                            (sanitize_string(name, 255), next_cat))
                cat_by_norm[norm(name)] = cur.fetchone()["id"]
        seen = set()
        for row in rows:
            it = items[row["i"]]
            cid = cat_by_norm[norm(it["category"])]
            vals = {k: sanitize_string(it[k], 500) for k in ("name", "brand", "box_weight", "packing", "price_note")}
            target = None
            if row["status"] == "update":
                target = row["match"]["id"]
            elif row["status"] == "maybe":
                choice = decisions.get(row["i"], row.get("default", 0))
                if choice and choice in {c["id"] for c in row["candidates"]} and choice not in seen:
                    target = choice
            if target:
                # The item takes the file's wording and place; its votes stay
                cur.execute(
                    """UPDATE ref_vote_items SET category_id = %s, name = %s, brand = %s, box_weight = %s, packing = %s,
                              price_cashless = %s, price_cash = %s, price_note = %s, sort_order = %s, is_active = TRUE
                       WHERE id = %s""",
                    (cid, vals["name"], vals["brand"], vals["box_weight"], vals["packing"],
                     it["price_cashless"], it["price_cash"], vals["price_note"], row["i"] + 1, target),
                )
                seen.add(target)
                if row["status"] == "update":
                    updated += 1
                else:
                    merged += 1
            else:
                cur.execute(
                    """INSERT INTO ref_vote_items (category_id, name, brand, box_weight, packing,
                           price_cashless, price_cash, price_note, sort_order)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                    (cid, vals["name"], vals["brand"], vals["box_weight"], vals["packing"],
                     it["price_cashless"], it["price_cash"], vals["price_note"], row["i"] + 1),
                )
                seen.add(cur.fetchone()["id"])
                added += 1
        hidden = 0
        if hide_missing and seen:
            cur.execute("UPDATE ref_vote_items SET is_active = FALSE WHERE is_active AND NOT (id = ANY(%s)) RETURNING id", (list(seen),))
            hidden = len(cur.fetchall())
    return jsonify({"categories": len(categories), "items": len(items), "added": added,
                    "updated": updated + merged, "merged": merged, "hidden": hidden, "skipped": skipped})


@bp.route("/api/admin/vote/categories/<int:cid>", methods=["PATCH"])
def api_admin_vote_category(cid):
    d = request.json or {}
    sets, params = [], []
    if "markup_percent" in d:
        m = _num(d.get("markup_percent"))
        if m is not None and (m < -100 or m > 1000):
            return jsonify({"error": "Наценка — число от −100 до 1000 %"}), 400
        sets.append("markup_percent = %s"); params.append(m)
    if "name" in d:
        name = sanitize_string(d.get("name") or "", 255)
        if not name:
            return jsonify({"error": "Название не может быть пустым"}), 400
        sets.append("name = %s"); params.append(name)
    if "sort_order" in d:
        sets.append("sort_order = %s"); params.append(int(_num(d.get("sort_order")) or 0))
    if not sets:
        return jsonify({"error": "Нечего менять"}), 400
    with get_db() as cur:
        cur.execute(f"UPDATE ref_vote_categories SET {', '.join(sets)} WHERE id = %s RETURNING *", params + [cid])
        row = cur.fetchone()
    return jsonify(_row_to_dict(row)) if row else (jsonify({"error": "Категория не найдена"}), 404)


@bp.route("/api/admin/vote/categories/<int:cid>", methods=["DELETE"])
def api_admin_vote_category_delete(cid):
    with get_db() as cur:
        cur.execute("DELETE FROM ref_vote_categories WHERE id = %s", (cid,))
    return jsonify({"ok": True})


@bp.route("/api/admin/vote/items/<int:item_id>", methods=["PATCH"])
def api_admin_vote_item(item_id):
    d = request.json or {}
    sets, params = [], []
    if "price_override" in d:
        p = _num(d.get("price_override"))
        if p is not None and (p < 0 or p > 100_000_000):
            return jsonify({"error": "Некорректная цена"}), 400
        sets.append("price_override = %s"); params.append(p)
    if "is_active" in d:
        sets.append("is_active = %s"); params.append(bool(d.get("is_active")))
    for key, size in (("name", 500), ("brand", 255), ("box_weight", 100), ("packing", 100), ("price_note", 100)):
        if key in d:
            value = sanitize_string(d.get(key) or "", size)
            if key == "name" and not value:
                return jsonify({"error": "Название не может быть пустым"}), 400
            sets.append(f"{key} = %s"); params.append(value)
    for key in ("price_cash", "price_cashless"):
        if key in d:
            sets.append(f"{key} = %s"); params.append(_num(d.get(key)))
    if not sets:
        return jsonify({"error": "Нечего менять"}), 400
    with get_db() as cur:
        cur.execute(f"UPDATE ref_vote_items SET {', '.join(sets)} WHERE id = %s RETURNING *", params + [item_id])
        row = cur.fetchone()
    return jsonify(_row_to_dict(row)) if row else (jsonify({"error": "Позиция не найдена"}), 404)


@bp.route("/api/admin/vote/items/<int:item_id>", methods=["DELETE"])
def api_admin_vote_item_delete(item_id):
    with get_db() as cur:
        cur.execute("DELETE FROM ref_vote_items WHERE id = %s", (item_id,))
    return jsonify({"ok": True})


@bp.route("/api/admin/vote/reset", methods=["POST"])
def api_admin_vote_reset():
    with get_db() as cur:
        cur.execute("DELETE FROM ref_vote_votes")
    return jsonify({"ok": True})


@bp.route("/api/admin/vote/clear", methods=["POST"])
def api_admin_vote_clear():
    with get_db() as cur:
        cur.execute("DELETE FROM ref_vote_categories")
        cur.execute("DELETE FROM ref_vote_items")
    return jsonify({"ok": True})


@bp.route("/api/admin/vote/results.csv")
def api_admin_vote_results():
    with get_db() as cur:
        _settings_, cats = _load(cur, include_hidden=True)
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Категория", "Наименование", "Бренд", "Вес коробки", "Фасовка",
                "Цена безнал", "Цена нал", "Наша цена", "Голосов", "Показывается"])
    rows = [(c, it) for c in cats for it in c["items"]]
    rows.sort(key=lambda x: -int(x[1].get("votes") or 0))
    def cell(value):
        """Text from a supplier's price list: Excel must not run it as a formula."""
        value = str(value or "")
        return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
    for c, it in rows:
        w.writerow([cell(c["name"]), cell(it["name"]), cell(it["brand"]), cell(it["box_weight"]), cell(it["packing"]),
                    it.get("price_cashless") or "", it.get("price_cash") or "", it.get("price") or "",
                    it.get("votes") or 0, "да" if it.get("is_active") else "нет"])
    data = "﻿" + out.getvalue()
    return Response(data, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=vote_results.csv"})
