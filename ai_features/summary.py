"""Daily business summary: all figures are computed here, never by the model."""
import hashlib
import json
from datetime import date, datetime, timedelta
from statistics import median

from . import data, llm
from .config import APPROACHING_DAYS, LANGUAGES
from .texts import TEXT

_cache: dict[str, dict] = {}


def money(value: float) -> str:
    sign, value = ("-" if value < 0 else ""), abs(round(value, 2))
    whole, paise = f"{value:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join(groups + [tail])
    return f"{sign}₹{text}" + ("" if paise == "00" else "." + paise)


def is_unusual(history: list[float], value: float) -> bool:
    """Robust z-score (median/MAD) over days that had activity; needs 10 such days."""
    active = [v for v in history if v > 0]
    if len(active) < 10 or value <= 0:
        return False
    mid = median(active)
    spread = median(abs(v - mid) for v in active) * 1.4826 or mid * 0.25
    return (value - mid) / spread > 3.5


def facts(conn, since: str, today: date | None = None) -> dict:
    today = today or date.today()
    tomorrow = today + timedelta(days=1)
    month_start, prev_start, prev_end = data.month_bounds(today)
    orders = data.live_orders(conn)
    open_orders = [o for o in orders if o["status"] != "Delivered"]
    working = [o for o in open_orders if o["status"] != "Completed"]
    owing = [o for o in orders if o["balance"] > 0]
    f = {
        "due_today": sum(o["due"] == today for o in open_orders),
        "completed_today": int(data.scalar(
            conn, "SELECT COUNT(*) AS v FROM orders WHERE completed_at >= ? AND completed_at < ?",
            (today.isoformat(), tomorrow.isoformat()))),
        "pending": len(working),
        "ready": len(open_orders) - len(working),
        "overdue": sum(bool(o["due"] and o["due"] < today) for o in working),
        "approaching": sum(bool(o["due"] and today < o["due"] <= today + timedelta(days=APPROACHING_DAYS))
                           for o in working),
        "outstanding": round(sum(o["balance"] for o in owing), 2),
        "debtors": len({o["customer_id"] for o in owing}),
        "paid_today": data.payments_between(conn, today, tomorrow, since),
        "paid_month": data.payments_between(conn, month_start, tomorrow, since),
    }
    for label, start in (("today", today), ("month", month_start)):
        f[f"income_{label}"] = data.income(conn, start, tomorrow)
        f[f"expense_{label}"] = data.expense(conn, start, tomorrow)
        f[f"profit_{label}"] = round(f[f"income_{label}"] - f[f"expense_{label}"], 2)
    for kind, func in (("income", data.income), ("expense", data.expense)):
        before = func(conn, prev_start, prev_end)
        change = round((f[f"{kind}_month"] - before) / before * 100) if before else None
        f[f"{kind}_change"] = change
    start = today - timedelta(days=90)
    for kind, args in (("income", ("orders", "total_amount", "created_at", start, today, "status <> 'Cancelled'")),
                       ("expense", ("expenses", "amount", "created_at", start, today))):
        f[f"{kind}_spike"] = is_unusual(list(data.daily(conn, *args).values()), f[f"{kind}_today"])
    return f


def insight_codes(f: dict) -> list[str]:
    codes = [name for name, on in (
        ("i_overdue", f["overdue"]), ("i_due_today", f["due_today"]), ("i_outstanding", f["outstanding"] > 0),
        ("i_ready", f["ready"]), ("i_expense_spike", f["expense_spike"]), ("i_income_spike", f["income_spike"]),
        ("i_income_change", abs(f["income_change"] or 0) >= 20),
        ("i_expense_change", abs(f["expense_change"] or 0) >= 20)) if on]
    return codes or ["i_quiet"]


def display_values(f: dict) -> dict:
    counts = {"due_today", "completed_today", "pending", "ready", "overdue", "approaching", "debtors"}
    out = {}
    for key, value in f.items():
        if key.endswith("_change"):
            out[key] = "-" if value is None else f"{value:+d}%"
        elif not key.endswith("_spike"):
            out[key] = str(value) if key in counts else money(value)
    return out


def ai_insights(f: dict, values: dict, lang: str):
    schema = {"type": "object", "additionalProperties": False, "required": ["insights"],
              "properties": {"insights": {"type": "array", "items": {"type": "string"}}}}
    system = (f"You advise a tailoring shop owner in {LANGUAGES[lang]['name']}. Write 2 to 4 short insights "
              "with practical suggestions, using only the facts given. Never write any digit or amount: refer to "
              "a value only by its placeholder, such as {overdue}. Do not invent causes.")
    result = llm.complete_json(system, json.dumps({"facts": f, "placeholders": sorted(values)}), schema)
    lines = [llm.grounded(t, values) for t in (result or {}).get("insights", [])[:4]]
    return lines if lines and all(lines) else None


def build(conn, since: str, lang: str, refresh=False) -> dict:
    t = TEXT[lang]
    f = facts(conn, since)
    values = display_values(f)
    key = hashlib.sha256(json.dumps([f, lang, str(date.today())], sort_keys=True).encode()).hexdigest()
    cached = None if refresh else _cache.get(key)
    if cached is None:
        lines = ai_insights(f, values, lang)
        cached = {"ai": bool(lines), "insights": lines or [t[c].format(**values) for c in insight_codes(f)]}
        if len(_cache) > 50:
            _cache.clear()
        _cache[key] = cached
    sections = {
        "delivery": ["due_today", "completed_today", "pending", "ready", "overdue", "approaching"],
        "payment": ["paid_today", "paid_month", "outstanding"],
        "finance": ["income_today", "expense_today", "profit_today", "income_month", "expense_month", "profit_month"],
    }
    owing: dict = {}
    for o in data.live_orders(conn):
        if o["balance"] > 0:
            row = owing.setdefault(o["customer_id"], {"name": o["name"], "balance": 0})
            row["balance"] += o["balance"]
    empty = not data.scalar(conn, "SELECT (SELECT COUNT(*) FROM orders) + (SELECT COUNT(*) FROM expenses) AS v")
    month_start = date.today().replace(day=1)
    note = None
    if since and data.as_date(since) >= month_start:
        note = f"Payment tracking began {since[:10]}; earlier balance payments are not included."
    return {
        "greeting": t["greeting"], "empty": t["empty"] if empty else None,
        "sections": {k: [t[n].format(**values) for n in names] for k, names in sections.items()},
        "debtors": [{"name": r["name"], "balance": money(r["balance"])}
                    for r in sorted(owing.values(), key=lambda r: -r["balance"])[:10]],
        "insights": cached["insights"], "source": "ai" if cached["ai"] else "rules",
        "note": note, "generated_at": datetime.now().strftime("%H:%M"), "facts": f,
    }
