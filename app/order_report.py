"""Orders report for a period: what the orders cost the shop and what the
buyers paid, as a PDF for the admin (the cooperative's old admin had one).

Two lists:
  • «Закупка — без наценки»: every position ordered in the period, how many,
    at what purchase price, and what it cost the shop;
  • «Заказы — с наценкой»: every order with its contents and what the buyer
    paid.

The purchase price of a line is the one saved when the order was placed
(ref_order_costs). Orders placed before a price was entered fall back to the
price the item has now, and are marked so.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fpdf import FPDF
from fpdf.fonts import FontFace

TZ = ZoneInfo("Europe/Moscow")
FONT_DIR = os.path.join(os.path.dirname(__file__), "fonts")
MAX_ORDERS = 5000

STATUS_LABELS = {
    "new": "Ожидает подтверждения",
    "accepted": "Принят",
    "processing": "В обработке",
    "shipping": "В доставке",
    "done": "Выдан",
    "cancelled": "Отменён",
}
# In the orders table, as the admin's list says them: a long one breaks the column
SHORT_STATUS = {**STATUS_LABELS, "new": "Новый"}
PAID = ("accepted", "processing", "shipping", "done")
SCOPES = {
    "active": "Все, кроме отменённых",
    "paid": "Оплаченные (принят и дальше)",
    **{k: v for k, v in STATUS_LABELS.items()},
}


def _scope_sql(scope: str) -> tuple[str, tuple]:
    if scope == "paid":
        return "o.status = ANY(%s)", (list(PAID),)
    if scope in STATUS_LABELS:
        return "o.status = %s", (scope,)
    return "o.status <> 'cancelled'", ()


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _items(raw) -> list:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            return []
    return raw if isinstance(raw, list) else []


def collect(cur, date_from: date, date_to: date, scope: str = "active") -> dict:
    where, params = _scope_sql(scope)
    cur.execute(
        f"""SELECT o.id, o.created_at, o.full_name, o.phone, o.status, o.items, o.total,
                   COALESCE(o.discount_amount, 0) AS discount_amount, o.promo_code
            FROM coop_orders o
            WHERE (o.created_at AT TIME ZONE 'Europe/Moscow')::date BETWEEN %s AND %s AND {where}
            ORDER BY o.created_at ASC, o.id ASC LIMIT {MAX_ORDERS}""",
        (date_from, date_to, *params),
    )
    orders = [dict(r) for r in cur.fetchall()]
    ids = [o["id"] for o in orders]

    saved: dict = {}
    if ids:
        cur.execute(
            "SELECT order_id, product_id, variant_id, purchase_price FROM ref_order_costs WHERE order_id = ANY(%s)",
            (ids,),
        )
        for r in cur.fetchall():
            saved[(r["order_id"], r["product_id"], r["variant_id"])] = _num(r["purchase_price"])

    pids, vids = set(), set()
    for o in orders:
        o["items"] = _items(o["items"])
        for it in o["items"]:
            if it.get("id") is not None:
                pids.add(int(it["id"]))
            if it.get("variant_id") is not None:
                vids.add(int(it["variant_id"]))
    now_product, now_variant = {}, {}
    if pids:
        cur.execute("SELECT id, purchase_price FROM coop_products WHERE id = ANY(%s)", (list(pids),))
        now_product = {r["id"]: r["purchase_price"] for r in cur.fetchall()}
    if vids:
        cur.execute("SELECT id, purchase_price FROM ref_product_variants WHERE id = ANY(%s)", (list(vids),))
        now_variant = {r["id"]: r["purchase_price"] for r in cur.fetchall()}

    positions: dict = {}
    sales_total = cost_total = lines_total = 0.0
    missing_qty = 0
    estimated = False
    for o in orders:
        for it in o["items"]:
            pid = int(it["id"]) if it.get("id") is not None else None
            vid = int(it["variant_id"]) if it.get("variant_id") is not None else None
            qty = int(_num(it.get("qty")) or 1)
            line = _num(it.get("price")) * qty
            lines_total += line
            unit, now = saved.get((o["id"], pid, vid)), False
            if unit is None:
                cur_v = now_variant.get(vid) if vid is not None else None
                cur_p = now_product.get(pid) if pid is not None else None
                fallback = cur_v if cur_v is not None else cur_p
                if fallback is not None:
                    unit, now = _num(fallback), True
            # Saved and present-day prices stay apart, so the * marks only the latter
            key = (pid, vid, unit, now)
            pos = positions.setdefault(key, {
                "name": str(it.get("name") or f"Товар №{pid}"), "qty": 0, "unit": unit,
                "cost": 0.0, "sales": 0.0, "estimated": False,
            })
            pos["qty"] += qty
            pos["sales"] += line
            if unit is None:
                missing_qty += qty
            else:
                pos["cost"] += unit * qty
                cost_total += unit * qty
            if now:
                pos["estimated"] = estimated = True
        sales_total += _num(o["total"])

    rows = sorted(positions.values(), key=lambda p: (p["unit"] is None, p["name"].lower(), p["unit"] or 0))
    return {
        "from": date_from, "to": date_to, "scope": scope, "scope_label": SCOPES.get(scope, SCOPES["active"]),
        "orders": orders, "positions": rows,
        "orders_count": len(orders),
        "sales_total": round(sales_total, 2),
        "cost_total": round(cost_total, 2),
        "margin": round(sales_total - cost_total, 2),
        "lines_total": round(lines_total, 2),
        "missing_qty": missing_qty,
        "estimated": estimated,
        "truncated": len(orders) >= MAX_ORDERS,
    }


def summary(data: dict) -> dict:
    """What the admin page shows before the PDF is downloaded."""
    return {k: data[k] for k in ("orders_count", "sales_total", "cost_total", "margin", "missing_qty", "estimated", "truncated")} | {
        "positions": len(data["positions"]),
    }


# ── PDF ─────────────────────────────────────────
INK = (17, 17, 17)
MUTED = (92, 86, 71)
SUN = (255, 214, 10)
SUN_SOFT = (255, 240, 168)
CREAM = (255, 251, 235)
LINE = (226, 220, 200)
PINK = (196, 15, 88)


def money(v: float) -> str:
    s = f"{abs(v):,.2f}"
    if s.endswith(".00"):
        s = s[:-3]
    return ("−" if v < 0 else "") + s.replace(",", " ").replace(".", ",") + " ₽"


def _d(v: date) -> str:
    return v.strftime("%d.%m.%Y")


class _Doc(FPDF):
    title_text = ""

    def footer(self):
        self.set_y(-12)
        self.set_font("Golos", size=7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, f"RefSale · {self.title_text}", align="L")
        self.set_x(-40)
        self.cell(26, 5, f"стр. {self.page_no()} из {{nb}}", align="R")


def render_pdf(data: dict) -> bytes:
    pdf = _Doc(orientation="P", unit="mm", format="A4")
    pdf.title_text = f"заказы {_d(data['from'])} — {_d(data['to'])}"
    pdf.set_margins(14, 14, 14)
    pdf.set_auto_page_break(True, margin=16)
    pdf.add_font("Golos", "", os.path.join(FONT_DIR, "GolosText-Regular.ttf"))
    pdf.add_font("Golos", "B", os.path.join(FONT_DIR, "GolosText-Bold.ttf"))
    pdf.set_title(f"Заказы RefSale {_d(data['from'])} — {_d(data['to'])}")
    pdf.set_author("RefSale")
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin

    # Header band
    pdf.set_fill_color(*SUN)
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.5)
    pdf.rect(pdf.l_margin, 14, width, 24, style="DF")
    pdf.set_xy(pdf.l_margin + 6, 18)
    pdf.set_text_color(*INK)
    pdf.set_font("Golos", "B", 17)
    pdf.cell(0, 8, "Отчёт по заказам RefSale")
    pdf.set_xy(pdf.l_margin + 6, 27)
    pdf.set_font("Golos", "", 9.5)
    made = datetime.now(TZ).strftime("%d.%m.%Y %H:%M")
    pdf.cell(0, 6, f"{_d(data['from'])} — {_d(data['to'])} · {data['scope_label']} · сформирован {made} (МСК)")
    pdf.set_y(44)

    # Summary cards
    cards = [
        ("Заказов", str(data["orders_count"])),
        ("Сумма заказов, с наценкой", money(data["sales_total"])),
        ("Закупка, без наценки", money(data["cost_total"])),
        ("Наценка (разница)", money(data["margin"])),
    ]
    gap = 3
    cw = (width - gap * 3) / 4
    y = pdf.get_y()
    for i, (label, value) in enumerate(cards):
        x = pdf.l_margin + i * (cw + gap)
        pdf.set_fill_color(*(SUN_SOFT if i == 3 else CREAM))
        pdf.set_draw_color(*INK)
        pdf.set_line_width(0.3)
        pdf.rect(x, y, cw, 19, style="DF")
        pdf.set_xy(x + 3, y + 3)
        pdf.set_font("Golos", "", 7.5)
        pdf.set_text_color(*MUTED)
        pdf.cell(cw - 6, 4, label)
        pdf.set_xy(x + 3, y + 9)
        pdf.set_font("Golos", "B", 13)
        pdf.set_text_color(*INK)
        pdf.cell(cw - 6, 7, value)
    pdf.set_y(y + 23)

    notes = []
    if data["missing_qty"]:
        notes.append(f"У {data['missing_qty']} шт. товаров нет цены закупки — они не вошли в сумму закупки и наценку. "
                     "Цену можно указать в админке: Магазин → Цены или в карточке товара.")
    if data["estimated"]:
        notes.append("* — заказ сделан до того, как указали цену закупки: взята цена закупки, которая стоит у товара сейчас.")
    if _gift_and_rounding(data) > 0.5:
        notes.append(f"Сумма заказов учитывает подарочные скидки первой покупки: по позициям выходит {money(data['lines_total'])}.")
    if data["truncated"]:
        notes.append(f"Показаны первые {MAX_ORDERS} заказов — выберите период короче.")
    if notes:
        pdf.set_font("Golos", "", 8)
        pdf.set_text_color(*PINK)
        for n in notes:
            pdf.multi_cell(width, 4.2, n, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    head = FontFace(family="Golos", emphasis="BOLD", color=INK, fill_color=SUN, size_pt=8)

    # 1. Purchase list
    _section(pdf, "1. Закупка — без наценки", f"{len(data['positions'])} позиций · итого {money(data['cost_total'])}")
    pdf.set_font("Golos", "", 8)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(0.2)
    with pdf.table(col_widths=(86, 16, 26, 28, 26), text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT", "RIGHT"),
                   headings_style=head, line_height=4.6, padding=1.4,
                   cell_fill_color=CREAM, cell_fill_mode="ROWS", borders_layout="HORIZONTAL_LINES") as t:
        t.row(("Товар", "Кол-во", "Закупка, шт", "Закупка, сумма", "Продажа"))
        for p in data["positions"]:
            star = " *" if p["estimated"] else ""
            unit = money(p["unit"]) + star if p["unit"] is not None else "нет цены"
            cost = money(p["cost"]) if p["unit"] is not None else "—"
            t.row((p["name"], str(p["qty"]), unit, cost, money(p["sales"])))
        bold = FontFace(family="Golos", emphasis="BOLD", fill_color=SUN_SOFT)
        r = t.row(style=bold)
        r.cell("Итого")
        r.cell(str(sum(p["qty"] for p in data["positions"])))
        r.cell("")
        r.cell(money(data["cost_total"]))
        r.cell(money(data["lines_total"]))

    # 2. Orders list
    pdf.ln(6)
    _section(pdf, "2. Заказы — с наценкой", f"{data['orders_count']} заказов · итого {money(data['sales_total'])}")
    pdf.set_font("Golos", "", 7.6)
    pdf.set_text_color(*INK)
    with pdf.table(col_widths=(13, 21, 36, 70, 24, 21), text_align=("LEFT", "LEFT", "LEFT", "LEFT", "LEFT", "RIGHT"),
                   headings_style=head, line_height=4.2, padding=1.4,
                   cell_fill_color=CREAM, cell_fill_mode="ROWS", borders_layout="HORIZONTAL_LINES") as t:
        t.row(("№", "Дата", "Покупатель", "Состав", "Статус", "Сумма"))
        for o in data["orders"]:
            when = o["created_at"].astimezone(TZ).strftime("%d.%m.%Y\n%H:%M") if o.get("created_at") else ""
            who = (o.get("full_name") or "Покупатель") + (f"\n{o['phone']}" if o.get("phone") else "")
            items = "\n".join(f"{it.get('name') or '—'} × {int(_num(it.get('qty')) or 1)} — {money(_num(it.get('price')) * int(_num(it.get('qty')) or 1))}"
                              for it in o["items"]) or "—"
            disc = _num(o.get("discount_amount"))
            total = money(_num(o["total"])) + (f"\nскидка {money(disc)}" if disc > 0.5 else "")
            t.row((str(o["id"]), when, who, items, SHORT_STATUS.get(o["status"], o["status"] or ""), total))
        bold = FontFace(family="Golos", emphasis="BOLD", fill_color=SUN_SOFT)
        r = t.row(style=bold)
        r.cell("Итого", colspan=5)
        r.cell(money(data["sales_total"]))

    return bytes(pdf.output())


def _gift_and_rounding(data: dict) -> float:
    """What the first-purchase gifts took off: the lines minus what was paid."""
    return max(0.0, data["lines_total"] - data["sales_total"])


def _section(pdf: FPDF, title: str, note: str) -> None:
    if pdf.get_y() > pdf.h - 50:
        pdf.add_page()
    pdf.set_text_color(*INK)
    pdf.set_font("Golos", "B", 12.5)
    pdf.cell(0, 7, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Golos", "", 8.5)
    pdf.set_text_color(*MUTED)
    pdf.cell(0, 5, note, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1.5)
