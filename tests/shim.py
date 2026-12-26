"""Run the real app against SQLite. This does NOT verify SQL Server behaviour."""
import os
import re
import sqlite3
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.modules["pyodbc"] = types.SimpleNamespace(Error=sqlite3.Error, IntegrityError=sqlite3.IntegrityError,
                                              connect=None)


def translate(sql: str) -> str:
    q = sql.replace("NVARCHAR(MAX)", "TEXT")
    q = re.sub(r"IF OBJECT_ID\('\w+', 'U'\) IS NULL CREATE TABLE", "CREATE TABLE IF NOT EXISTS", q)
    q = re.sub(r"INT IDENTITY\(1,1\) PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT", q)
    q = re.sub(r"\bISNULL\(", "IFNULL(", q)
    q = re.sub(r"DATEDIFF\(day, CAST\((\w+) AS DATE\), CAST\((\w+) AS DATE\)\)",
               r"CAST(julianday(date(\2)) - julianday(date(\1)) AS INT)", q)
    q = re.sub(r"CAST\(([\w.]+) AS DATE\)", r"date(\1)", q)
    q = q.replace("TRY_CAST(", "CAST(").replace("SUBSTRING(", "substr(")
    while top := re.search(r"\bSELECT\s+TOP\s+\(?(\d+)\)?", q, re.I):
        depth, end = 0, len(q)
        for i in range(top.end(), len(q)):
            depth += {"(": 1, ")": -1}.get(q[i], 0)
            if depth < 0:
                end = i
                break
        q = q[:top.start()] + "SELECT" + q[top.end():end] + f" LIMIT {top.group(1)}" + q[end:]
    return q


class Row(dict):
    def __getitem__(self, key):
        return list(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


class Cursor:
    def __init__(self, cursor):
        self.c = cursor

    def execute(self, sql, params=()):
        try:
            self.c.execute(translate(sql), tuple(params))
        except sqlite3.OperationalError:
            print("SHIM SQL FAILED:", " ".join(translate(sql).split())[:600])
            raise
        self.lastrowid = self.c.lastrowid
        return self

    def _row(self, row):
        return Row(zip([d[0] for d in self.c.description], row))

    def fetchone(self):
        row = self.c.fetchone()
        return None if row is None else self._row(row)

    def fetchall(self):
        return [self._row(r) for r in self.c.fetchall()]


class Connection:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10)

    def cursor(self):
        return Cursor(self.db.cursor())

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)

    def commit(self):
        self.db.commit()

    def rollback(self):
        self.db.rollback()

    def close(self):
        self.db.close()


def load_app():
    """Build the existing tables from app.py's own CREATE/ALTER statements."""
    import app as application
    source = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    path = os.path.join(tempfile.mkdtemp(), "test.db")
    db = sqlite3.connect(path)
    live = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    for name, body in re.findall(r"CREATE TABLE (\w+) \((.*?)\n\s*\)\s*\n", live, re.S):
        if name == "licenses":
            continue
        try:
            db.execute(translate(f"CREATE TABLE IF NOT EXISTS {name} ({body})"))
        except sqlite3.Error as exc:
            print("skipped table", name, exc)
    for table, column, kind in re.findall(r"ALTER TABLE (\w+) ADD (\w+) (\w+(?:\([\w,]+\))?)", live):
        try:
            db.execute(translate(f"ALTER TABLE {table} ADD {column} {kind}"))
        except sqlite3.Error:
            pass
    # Used by the app but not created by the committed app.py (present in the live database).
    db.execute("CREATE TABLE IF NOT EXISTS vendor_purchase_orders (id INTEGER PRIMARY KEY, vendor_id INT, "
               "total_amount REAL, paid_amount REAL, status TEXT, purchased_at TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS order_material_items (id INTEGER PRIMARY KEY, order_id INT, "
               "inventory_id INT, uom_id INT, qty REAL, unit_price REAL, line_total REAL)")
    db.commit()
    db.close()
    application.get_db = lambda: Connection(path)
    application.validate_license = lambda: (True, "ok", None)
    application.db_table_exists = lambda conn, table: bool(conn.execute(
        "SELECT 1 AS found FROM sqlite_master WHERE name = ?", (table,)).fetchone())
    application.reseed_identity_if_empty = lambda *a, **k: None
    application._db_ready = True
    application.app.testing = True
    return application, path
