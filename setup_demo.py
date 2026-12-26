"""Create a local demo database with FAKE data. Never touches a database that already has customers.
Run from the project folder:  .venv\\Scripts\\python.exe setup_demo.py
"""
import os
import sys
from datetime import date, datetime, timedelta

from dotenv import load_dotenv

# Tables the application uses but its own init_db() does not create.
MISSING = {
    "vendor_purchase_orders": "purchase_no NVARCHAR(20), vendor_id INT, total_amount DECIMAL(10,2), "
                              "paid_amount DECIMAL(10,2), status NVARCHAR(50), payment_mode NVARCHAR(20), "
                              "notes NVARCHAR(MAX), purchased_at DATETIME2, created_at DATETIME2",
    "vendor_purchase_items": "purchase_id INT, inventory_id INT, uom_id INT, qty DECIMAL(18,3), "
                             "unit_price DECIMAL(10,2), selling_price DECIMAL(10,2), line_total DECIMAL(10,2), "
                             "item_name_snapshot NVARCHAR(255)",
    "vendor_purchase_images": "purchase_id INT, filename NVARCHAR(255)",
    "order_material_items": "order_id INT, inventory_id INT, uom_id INT, qty DECIMAL(18,3), "
                            "unit_price DECIMAL(10,2), line_total DECIMAL(10,2)",
    "subcategory_prices": "subcategory_id INT, price DECIMAL(10,2)",
    "work_salary_configs": "subcategory_id INT, amount DECIMAL(10,2)",
    "worker_work_salaries": "subcategory_id INT, amount DECIMAL(10,2)",
}


def create_database():
    import pyodbc
    name = (os.getenv("DB_DATABASE") or "").strip()
    if not name.lower().endswith("demo") or not name.replace("_", "").isalnum():
        sys.exit("STOP: set DB_DATABASE=tailor_demo in .env first.")
    base = (f"DRIVER={{{os.getenv('DB_DRIVER', 'ODBC Driver 17 for SQL Server')}}};"
            f"SERVER={os.getenv('DB_SERVER', '')};Trusted_Connection=yes;")
    master = pyodbc.connect(base + "DATABASE=master;", autocommit=True)
    master.execute(f"IF DB_ID('{name}') IS NULL CREATE DATABASE [{name}]")
    master.close()
    conn = pyodbc.connect(base + f"DATABASE={name};", autocommit=True)
    for table, columns in MISSING.items():
        conn.execute(f"IF OBJECT_ID('{table}', 'U') IS NULL "
                     f"CREATE TABLE {table} (id INT IDENTITY(1,1) PRIMARY KEY, {columns})")
    conn.close()
    return name


def seed(conn) -> bool:
    if int(conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"]):
        return False
    today = date.today()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def add(table, **values):
        columns = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        return conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(values.values())).lastrowid

    for position, garment in enumerate(("Shirt", "Pant", "Blouse")):
        category = add("categories", name=garment, measurement_type=garment.lower(), sort_order=position)
        add("subcategories", category_id=category, name="Regular")

    # (name, phone, garment, status, due in days, total, advance)
    orders = [("Demo Ravi", "9000000001", "Shirt", "In-Progress", 0, 1800, 500),
              ("Demo Priya", "9000000002", "Blouse", "Completed", -1, 900, 300),
              ("Demo Kumar", "9000000003", "Pant", "In-Progress", -3, 1200, 0),
              ("Demo Meena", "9000000004", "Blouse", "In-Progress", 2, 1500, 1500),
              ("Demo Arun", "9000000005", "Shirt", "Delivered", -2, 700, 700)]
    for number, (name, phone, garment, status, days, total, advance) in enumerate(orders, 1):
        due = (today + timedelta(days=days)).isoformat()
        customer = add("customers", name=name, phone=phone, customer_code=str(number), created_at=now)
        order = add("orders", customer_id=customer, customer_display_id=customer, order_no=f"{customer}/1",
                    invoice_id=f"DEMO{number:03d}", order_type="Tailoring", status=status, priority="Normal",
                    due_date=due, total_amount=total, advance_amount=advance, paid_amount=0, created_at=now)
        add("order_items", order_id=order, item_type=f"{garment} - Regular", qty=1,
            unit_price=total, line_total=total)
        add("measurements", customer_id=customer, order_id=order, measure_status=status, kind=garment,
            notes=f"Sub Category: Regular\nDelivery date: {due}", created_at=now)
    add("expenses", expense_no="DEMO-E1", expense_name="Thread and buttons", amount=350, created_at=now)
    add("expenses", expense_no="DEMO-E2", expense_name="Electricity", amount=600, created_at=now)
    conn.commit()
    return True


def main():
    load_dotenv(override=True)
    name = create_database()
    import app
    app.init_db()
    conn = app.get_db()
    created = seed(conn)
    conn.close()
    print(f"DEMO DATABASE READY: {name}" if created else f"{name} already has customers; nothing was added.")


if __name__ == "__main__":
    main()
