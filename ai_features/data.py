"""Read-only queries over existing tables, plus the additive payment ledger."""
import re
import threading
from datetime import date, datetime, timedelta

_lock = threading.Lock()
_DELIVERY = re.compile(r"^\s*delivery date:\s*(\d{4}-\d{2}-\d{2})", re.I | re.M)
GOT = "COALESCE(o.advance_amount,0)+COALESCE(o.paid_amount,0)"


def num(value) -> float:
    return round(float(value or 0), 2)


def as_date(value):
    if isinstance(value, datetime):
        return value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def scalar(conn, sql, params=()) -> float:
    return num(conn.execute(sql, params).fetchone()["v"])


def sync_payments(conn, get_setting, set_setting) -> str:
    """The app stores only cumulative paid amounts, so record each change with a time."""
    with _lock:
        since = get_setting("ai_payments_since", "")
        base_id = int(get_setting("ai_payments_base_id", "0") or 0)
        first = not since
        rows = conn.execute(
            f"SELECT o.id, {GOT} AS got, s.amount AS prev FROM orders o "
            "LEFT JOIN ai_payment_snapshot s ON s.order_id = o.id "
            f"WHERE s.order_id IS NULL OR s.amount <> {GOT}").fetchall()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for r in rows:
            got, prev = num(r["got"]), r["prev"]
            if prev is None:
                conn.execute("INSERT INTO ai_payment_snapshot (order_id, amount) VALUES (?, ?)", (r["id"], got))
                if first or r["id"] <= base_id:
                    continue
            else:
                conn.execute("UPDATE ai_payment_snapshot SET amount = ? WHERE order_id = ?", (got, r["id"]))
            delta = round(got - num(prev), 2)
            if delta:
                conn.execute("INSERT INTO ai_payment_events (order_id, amount, recorded_at) VALUES (?, ?, ?)",
                             (r["id"], delta, now))
        conn.commit()
        if first:
            since = now
            top = int(scalar(conn, "SELECT COALESCE(MAX(id),0) AS v FROM orders"))
            set_setting("ai_payments_base_id", str(top))
            set_setting("ai_payments_since", since)
        return since


def payments_between(conn, start: date, end: date, since: str) -> float:
    a, b = start.isoformat(), end.isoformat()
    total = scalar(conn, "SELECT COALESCE(SUM(amount),0) AS v FROM ai_payment_events "
                         "WHERE recorded_at >= ? AND recorded_at < ?", (a, b))
    # Before tracking began, only advances of orders booked in the period are known.
    base = 0.0
    if since and start <= as_date(since):
        base = scalar(conn, "SELECT COALESCE(SUM(advance_amount),0) AS v FROM orders "
                            "WHERE created_at >= ? AND created_at < ? AND created_at < ?",
                      (a, b, since[:19]))
    return round(total + base, 2)


def income(conn, start: date, end: date) -> float:
    """Same rule as the dashboard: value of non-cancelled orders by booking date."""
    return scalar(conn, "SELECT COALESCE(SUM(total_amount),0) AS v FROM orders WHERE status <> 'Cancelled' "
                        "AND order_type IN ('Tailoring','Alteration','Material') "
                        "AND created_at >= ? AND created_at < ?", (start.isoformat(), end.isoformat()))


def expense(conn, start: date, end: date) -> float:
    """`expenses` is the single source of truth (salaries are mirrored into it)."""
    return scalar(conn, "SELECT COALESCE(SUM(amount),0) AS v FROM expenses WHERE created_at >= ? AND created_at < ?",
                  (start.isoformat(), end.isoformat()))


def daily(conn, table, column, date_col, start: date, end: date, where="1 = 1") -> dict:
    rows = conn.execute(f"SELECT {date_col} AS d, {column} AS a FROM {table} "
                        f"WHERE {where} AND {date_col} >= ? AND {date_col} < ?",
                        (start.isoformat(), end.isoformat())).fetchall()
    out: dict = {}
    for r in rows:
        day = as_date(r["d"])
        out[day] = out.get(day, 0) + num(r["a"])
    return out


def live_orders(conn) -> list[dict]:
    """Orders that are still open or still owe money, with effective delivery dates."""
    where = ("o.status <> 'Cancelled' AND (o.status <> 'Delivered' "
             f"OR COALESCE(o.total_amount,0) - ({GOT}) > 0.009)")
    rows = conn.execute(
        "SELECT o.id, o.customer_id, o.customer_display_id, o.order_no, o.order_type, o.order_type_seq, o.status, "
        "o.due_date, o.total_amount, o.advance_amount, o.paid_amount, c.name, c.phone "
        f"FROM orders o JOIN customers c ON c.id = o.customer_id WHERE {where}").fetchall()
    measures = conn.execute(
        "SELECT m.order_id, m.kind, m.notes, m.measure_status FROM measurements m "
        f"JOIN orders o ON o.id = m.order_id WHERE {where}").fetchall()
    items = conn.execute(
        "SELECT i.order_id, i.item_type FROM order_items i "
        f"JOIN orders o ON o.id = i.order_id WHERE {where}").fetchall()
    result = []
    for row in rows:
        order = dict(row)
        mine = [m for m in measures if m["order_id"] == order["id"]]
        dates = [as_date(found.group(1)) for m in mine
                 if str(m["measure_status"] or "").lower() != "delivered"
                 and (found := _DELIVERY.search(m["notes"] or ""))]
        dates = [d for d in dates if d]
        order["due"] = min(dates) if dates else as_date(order["due_date"])
        names = [str(i["item_type"]).split("-")[0].strip() for i in items if i["order_id"] == order["id"]]
        order["items"] = ", ".join(dict.fromkeys(names)) or "tailoring"
        order["balance"] = max(round(num(order["total_amount"]) - num(order["advance_amount"])
                                     - num(order["paid_amount"]), 2), 0)
        result.append(order)
    return result


def month_bounds(today: date):
    start = today.replace(day=1)
    prev_start = (start - timedelta(days=1)).replace(day=1)
    prev_end = min(prev_start + timedelta(days=today.day), start)
    return start, prev_start, prev_end
