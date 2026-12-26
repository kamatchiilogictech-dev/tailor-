"""Payment / delivery reminders. Nothing is ever sent automatically."""
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote

from . import data, llm
from .config import APPROACHING_DAYS, LANGUAGES, REMINDER_COOLDOWN_HOURS
from .summary import money
from .texts import TEXT

KINDS = ("payment", "delivery")


def preferences(conn) -> dict:
    rows = conn.execute("SELECT phone, opted_out, language FROM ai_customer_prefs").fetchall()
    return {r["phone"]: (bool(r["opted_out"]), r["language"]) for r in rows}


def save_preference(conn, phone: str, opted_out: bool, language) -> None:
    conn.execute("DELETE FROM ai_customer_prefs WHERE phone = ?", (phone,))
    conn.execute("INSERT INTO ai_customer_prefs (phone, opted_out, language) VALUES (?, ?, ?)",
                 (phone, 1 if opted_out else 0, language))
    conn.commit()


def recently_opened(conn, order_id: int, kind: str) -> str:
    cutoff = (datetime.now() - timedelta(hours=REMINDER_COOLDOWN_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    row = conn.execute("SELECT MAX(opened_at) AS v FROM ai_reminder_history WHERE order_id = ? AND kind = ? "
                       "AND opened_at >= ?", (order_id, kind, cutoff)).fetchone()
    return str(row["v"])[:16] if row and row["v"] else ""


def candidates(conn, normalize_number, order_label, default_lang: str) -> list[dict]:
    today = date.today()
    prefs = preferences(conn)
    out = []
    for o in data.live_orders(conn):
        kinds = []
        if o["balance"] > 0:
            kinds.append("payment")
        if o["status"] != "Delivered" and o["due"] and o["due"] <= today + timedelta(days=APPROACHING_DAYS):
            kinds.append("delivery")
        if not kinds:
            continue
        number = normalize_number(o["phone"])
        opted_out, language = prefs.get(number, (False, None))
        out.append({
            "order_id": o["id"], "customer_id": o["customer_id"], "name": o["name"], "number": number,
            "order_no": order_label(o), "items": o["items"], "status": o["status"],
            "due": o["due"].isoformat() if o["due"] else "", "balance": money(o["balance"]),
            "overdue": bool(o["due"] and o["due"] < today and o["status"] not in ("Completed", "Delivered")),
            "kinds": kinds, "opted_out": opted_out, "language": language or default_lang,
            "last_opened": {k: recently_opened(conn, o["id"], k) for k in kinds},
        })
    return sorted(out, key=lambda c: (not c["overdue"], c["due"] or "9999"))


def template_key(c: dict, kind: str) -> str:
    """'Ready' wording is used only when the order really is completed."""
    if kind == "payment":
        return "m_ready" if c["status"] == "Completed" else "m_payment"
    if c["status"] == "Completed":
        return "m_collect"
    return "m_overdue" if c["overdue"] else "m_delivery"


def generate(c: dict, kind: str, lang: str, shop: str) -> dict:
    key = template_key(c, kind)
    base = TEXT[lang][key]
    due = date.fromisoformat(c["due"]).strftime("%d-%m-%Y") if c["due"] else "-"
    values = {"name": c["name"], "items": c["items"], "balance": c["balance"], "date": due, "shop": shop}
    required = set(llm.PLACEHOLDER.findall(base)) - {"shop"}
    schema = {"type": "object", "additionalProperties": False, "required": ["message"],
              "properties": {"message": {"type": "string"}}}
    # The model sees only the template: no name, phone or amount leaves the server.
    result = llm.complete_json(
        f"Write one short, polite WhatsApp message in {LANGUAGES[lang]['name']} from a tailoring shop. Keep the "
        "meaning of the example and every placeholder exactly. Add no facts, digits or links.",
        "Example: " + base, schema)
    message = llm.grounded((result or {}).get("message"), values, required)
    return {"message": message or base.format(**values), "source": "ai" if message else "rules"}


def open_whatsapp(conn, c: dict, kind: str, lang: str, message: str) -> str:
    conn.execute("INSERT INTO ai_reminder_history (order_id, customer_id, kind, language, message, opened_at) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (c["order_id"], c["customer_id"], kind, lang, message,
                                                datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    return f"https://wa.me/{re.sub(r'[^0-9]', '', c['number'])}?text={quote(message, safe='')}"
