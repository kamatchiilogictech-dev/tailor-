import re
import unittest
from datetime import date, datetime, timedelta
from unittest import mock
from urllib.parse import unquote

from tests.shim import load_app

application, DB = load_app()
from ai_features import data, llm, reminders, summary, voice  # noqa: E402

TODAY = date.today()
NOW = datetime.now().strftime("%Y-%m-%d %H:%M")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = application.app.test_client()

    def setUp(self):
        self.db = application.get_db()
        self.addCleanup(self.db.close)
        self.client.get("/ai/api/reminders")  # creates the ai_ tables
        with self.client.session_transaction() as s:
            s["is_authenticated"] = True
        self.client.get("/ai/api/reminders")
        for table in ("ai_payment_snapshot", "ai_payment_events", "ai_reminder_history", "ai_customer_prefs",
                      "ai_voice_tokens", "order_items", "measurements", "order_notifications", "orders",
                      "customers", "expenses", "categories", "subcategories", "app_settings"):
            self.db.execute(f"DELETE FROM {table}")
        self.db.commit()

    def customer(self, name="Ravi", phone="9876543210"):
        cur = self.db.execute("INSERT INTO customers (name, phone, created_at) VALUES (?,?,?)", (name, phone, NOW))
        self.db.commit()
        return cur.lastrowid

    def order(self, cid, total=1800, advance=500, paid=0, status="In-Progress", due=0):
        cur = self.db.execute(
            "INSERT INTO orders (customer_id, due_date, status, priority, total_amount, advance_amount, paid_amount, "
            "order_type, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (cid, (TODAY + timedelta(days=due)).isoformat(), status, "Normal", total, advance, paid, "Tailoring", NOW))
        self.db.commit()
        return cur.lastrowid

    def post(self, url, payload):
        return self.client.post(url, json=payload)


class SummaryTests(Base):
    def test_empty_database(self):
        d = self.client.get("/ai/api/summary").get_json()
        self.assertTrue(d["empty"])
        self.assertEqual(d["facts"]["outstanding"], 0)

    def test_counts_and_money(self):
        cid = self.customer()
        self.order(cid, due=0)
        self.order(cid, total=1000, advance=0, due=-2)
        self.order(cid, total=700, advance=700, status="Delivered")
        self.order(cid, total=999, status="Cancelled", due=-5)
        self.db.execute("INSERT INTO expenses (expense_name, amount, created_at) VALUES ('thread', 300, ?)", (NOW,))
        self.db.commit()
        f = self.client.get("/ai/api/summary").get_json()["facts"]
        self.assertEqual((f["due_today"], f["overdue"], f["pending"]), (1, 1, 2))
        self.assertEqual(f["outstanding"], 2300)
        self.assertEqual((f["income_today"], f["expense_today"], f["profit_today"]), (3500, 300, 3200))
        self.assertEqual(f["income_month"], 3500)

    def test_payment_ledger_records_later_payments_once(self):
        oid = self.order(self.customer())
        first = self.client.get("/ai/api/summary").get_json()["facts"]["paid_today"]
        self.assertEqual(first, 500)
        self.db.execute("UPDATE orders SET paid_amount = 400 WHERE id = ?", (oid,))
        self.db.commit()
        for _ in range(2):
            paid = self.client.get("/ai/api/summary?refresh=1").get_json()["facts"]["paid_today"]
            self.assertEqual(paid, 900)

    def test_anomaly_and_indian_format(self):
        self.assertTrue(summary.is_unusual([100, 110, 90] * 5, 2000))
        self.assertFalse(summary.is_unusual([100] * 3, 2000))
        self.assertEqual(summary.money(1234567), "₹12,34,567")

    def test_model_cannot_invent_numbers(self):
        self.assertIsNone(llm.grounded("You earned 5000 today", {}))
        self.assertIsNone(llm.grounded("Owed {made_up}", {}))
        self.assertEqual(llm.grounded("Owed {x}", {"x": "₹5"}), "Owed ₹5")
        with mock.patch.object(llm, "complete_json", return_value={"insights": ["Profit is ₹9"]}):
            self.order(self.customer())
            self.assertEqual(self.client.get("/ai/api/summary?refresh=1").get_json()["source"], "rules")


class VoiceTests(Base):
    def setUp(self):
        super().setUp()
        self.cats = {}
        for name in ("Shirt", "Pant"):
            cid = self.db.execute("INSERT INTO categories (name, measurement_type) VALUES (?, ?)", (name, name.lower())).lastrowid
            self.db.execute("INSERT INTO subcategories (category_id, name) VALUES (?, 'Regular')", (cid,))
            self.cats[name] = cid
        self.db.commit()
        self.off = mock.patch.object(llm, "complete_json", return_value=None)
        self.off.start()
        self.addCleanup(self.off.stop)

    def extract(self, text):
        return voice.extract(self.db, text, application.find_customer_by_phone, today=date(2026, 12, 25))

    def test_english_example(self):
        cid = self.customer()
        d = self.extract("I want to create an order for customer Ravi. He needs one shirt and one pant. Shirt "
                         "delivery date is December 28. Pant delivery date is December 30. Total amount is 1800 "
                         "rupees. He has paid 500 rupees advance.")
        self.assertEqual((d["customer_name"], d["total_amount"], d["advance_amount"], d["balance"]),
                         ("Ravi", 1800, 500, 1300))
        self.assertEqual([(i["garment"], i["delivery_date"]) for i in d["items"]],
                         [("Shirt", "2026-12-28"), ("Pant", "2026-12-30")])
        self.assertEqual(d["matches"][0]["id"], cid)

    def test_tamil_and_missing_fields(self):
        d = self.extract("வாடிக்கையாளர் குமார். இரண்டு சட்டை டிசம்பர் 29. மொத்தம் 900 முன்பணம் 200")
        self.assertEqual((d["customer_name"], d["items"][0]["quantity"], d["total_amount"], d["advance_amount"]),
                         ("குமார்", 2, 900, 200))
        self.assertIn("phone number", d["missing"])
        self.assertIn("garment", self.extract("customer Anu")["missing"])

    def test_phone_is_not_sent_to_model(self):
        self.off.stop()
        with mock.patch.object(llm, "complete_json", return_value=None) as call:
            self.extract("customer Ravi 9876543210 one shirt")
            self.assertNotIn("9876543210", call.call_args[0][1])
        self.off.start()

    def form(self, token):
        return {"name": "Ravi", "phone": "9876543210", "measure_category_id": str(self.cats["Shirt"]),
                "measure_subcategory_id": "1", "measure_qty": "1", "measure_amount": "1800",
                "measure_delivery_date": "2026-12-28", "due_date": "2026-12-28", "total_amount": "1800",
                "advance_amount": "500", "payment_method": "Cash", "voice_order_token": token}

    def test_existing_save_route_and_duplicate_block(self):
        self.db.execute("UPDATE subcategories SET id = 1 WHERE category_id = ?", (self.cats["Shirt"],))
        self.db.commit()
        for _ in range(2):
            self.assertEqual(self.client.post("/orders/new", data=self.form("abc")).status_code, 302)
        self.assertEqual(data.scalar(self.db, "SELECT COUNT(*) AS v FROM orders"), 1)
        self.assertEqual(data.scalar(self.db, "SELECT SUM(amount) AS v FROM ai_payment_snapshot"), 500)


class ReminderTests(Base):
    def test_flow_url_duplicate_and_optout(self):
        oid = self.order(self.customer(), status="Completed", paid=0)
        c = self.client.get("/ai/api/reminders").get_json()["customers"][0]
        self.assertEqual((c["number"], c["balance"]), ("919876543210", "₹1,300"))
        req = {"order_id": oid, "kind": "payment", "language": "ta"}
        msg = self.post("/ai/api/reminders/generate", req).get_json()["message"]
        self.assertIn("₹1,300", msg)
        self.assertIn("வணக்கம்", msg)
        opened = self.post("/ai/api/reminders/open", {**req, "message": "Hi & ₹1,300?"}).get_json()
        self.assertTrue(opened["url"].startswith("https://wa.me/919876543210?text="))
        self.assertEqual(unquote(opened["url"].split("text=")[1]), "Hi & ₹1,300?")
        self.assertEqual(self.post("/ai/api/reminders/open", {**req, "message": "x"}).status_code, 409)
        self.post("/ai/api/reminders/preference", {"order_id": oid, "language": "en", "opted_out": True})
        self.assertEqual(self.post("/ai/api/reminders/generate", req).status_code, 409)

    def test_no_ready_claim_for_unfinished_order(self):
        self.assertEqual(reminders.template_key({"status": "In-Progress", "overdue": False}, "payment"), "m_payment")


class SecurityAndRegressionTests(Base):
    def test_login_and_csrf(self):
        anon = application.app.test_client()
        self.assertEqual(anon.get("/ai/api/summary").status_code, 302)
        self.assertEqual(self.client.post("/ai/api/language", data={"language": "ta"}).status_code, 403)
        self.assertEqual(self.client.post("/ai/api/language", json={"language": "ta"},
                                          headers={"Origin": "http://evil.example"}).status_code, 403)

    def test_existing_pages_render(self):
        self.order(self.customer())
        for url in ("/dashboard", "/orders", "/orders/new", "/orders/new/alteration", "/customers", "/expense",
                    "/expense/add", "/tailors", "/inventory", "/orders/new/material", "/settings", "/reports", "/ai/reminders"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertIn("ai-voice-panel", self.client.get("/orders/new").get_data(as_text=True))
        self.assertIn("ai-summary", self.client.get("/dashboard").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
