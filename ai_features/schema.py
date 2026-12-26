"""Additive tables only. No foreign keys, so existing deletes are never blocked."""

TABLES = {
    "ai_payment_snapshot": "order_id INT NOT NULL PRIMARY KEY, amount DECIMAL(12,2) NOT NULL",
    "ai_payment_events": "id INT IDENTITY(1,1) PRIMARY KEY, order_id INT NOT NULL, amount DECIMAL(12,2) NOT NULL, recorded_at DATETIME2 NOT NULL",
    "ai_reminder_history": "id INT IDENTITY(1,1) PRIMARY KEY, order_id INT NOT NULL, customer_id INT NOT NULL, kind NVARCHAR(20) NOT NULL, language NVARCHAR(10) NOT NULL, message NVARCHAR(MAX) NOT NULL, opened_at DATETIME2 NOT NULL",
    "ai_customer_prefs": "phone NVARCHAR(50) NOT NULL PRIMARY KEY, opted_out BIT NOT NULL, language NVARCHAR(10) NULL",
    "ai_voice_tokens": "token NVARCHAR(64) NOT NULL PRIMARY KEY, created_at DATETIME2 NOT NULL",
}


def up_sql() -> list[str]:
    return [f"IF OBJECT_ID('{name}', 'U') IS NULL CREATE TABLE {name} ({cols})" for name, cols in TABLES.items()]


def down_sql() -> list[str]:
    return [f"IF OBJECT_ID('{name}', 'U') IS NOT NULL DROP TABLE {name}" for name in TABLES]


def migrate(conn) -> None:
    for statement in up_sql():
        conn.execute(statement)
    conn.commit()
