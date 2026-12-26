"""AI automation add-on. Call register(app, ...) once; existing routes are unchanged."""
import logging
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import urlparse

from flask import Blueprint, jsonify, redirect, render_template, request, url_for

from . import data, llm, reminders, schema, summary, voice
from .config import LANGUAGES

log = logging.getLogger("ai_features")


def register(app, *, get_db, get_setting, set_setting, find_customer_by_phone,
             normalize_whatsapp_number, order_display_id):
    bp = Blueprint("ai", __name__, url_prefix="/ai")
    state = {"migrated": False}
    hits = defaultdict(deque)

    @contextmanager
    def database():
        conn = get_db()
        try:
            if not state["migrated"]:
                schema.migrate(conn)
                state["migrated"] = True
            yield conn
        finally:
            conn.close()

    def language():
        lang = get_setting("ai_language", "en")
        return lang if lang in LANGUAGES else "en"

    def shop_name():
        return get_setting("dashboard_company_name", "") or get_setting("company_name", "") or "our shop"

    def error(message, code=400):
        return jsonify({"ok": False, "message": message}), code

    @bp.before_request
    def guard():
        # Login is already enforced globally by the app. Add CSRF and rate-limit checks.
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if not request.is_json or (origin and urlparse(origin).netloc != request.host):
                return error("Request rejected.", 403)
            window = hits[request.path]
            now = time.monotonic()
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= 30:
                return error("Too many requests. Please wait a minute.", 429)
            window.append(now)

    @bp.errorhandler(Exception)
    def failed(exc):
        log.error("AI request failed: %s %s", request.path, type(exc).__name__)
        return error("Could not complete this request. Please try again.", 500)

    def body():
        payload = request.get_json(silent=True)
        return payload if isinstance(payload, dict) else {}

    @bp.get("/api/summary")
    def api_summary():
        with database() as conn:
            since = data.sync_payments(conn, get_setting, set_setting)
            result = summary.build(conn, since, language(), request.args.get("refresh") == "1")
        return jsonify({"ok": True, **result})

    @bp.post("/api/language")
    def api_language():
        lang = body().get("language")
        if lang not in LANGUAGES:
            return error("Unsupported language.")
        set_setting("ai_language", lang)
        return jsonify({"ok": True})

    @bp.post("/api/voice/extract")
    def api_voice():
        text = str(body().get("text") or "").strip()
        if not text or len(text) > 2000:
            return error("Enter or speak the order details (up to 2000 characters).")
        with database() as conn:
            result = voice.extract(conn, text, find_customer_by_phone)
        return jsonify({"ok": True, **result})

    def find(conn, order_id):
        rows = reminders.candidates(conn, normalize_whatsapp_number, order_display_id, language())
        return rows, next((c for c in rows if c["order_id"] == order_id), None)

    def checked(conn):
        payload = body()
        kind, lang = payload.get("kind"), payload.get("language")
        _, c = find(conn, payload.get("order_id"))
        if not c or kind not in c["kinds"] or lang not in LANGUAGES:
            return payload, None, error("This reminder is no longer needed. Refresh the list.", 409)
        if c["opted_out"]:
            return payload, None, error("This customer has opted out of reminders.", 409)
        if not c["number"]:
            return payload, None, error("This customer has no valid mobile number.")
        return payload, c, None

    @bp.get("/reminders")
    def reminders_page():
        return render_template("ai/reminders.html", languages=LANGUAGES, title="AI Reminders")

    @bp.get("/api/reminders")
    def api_reminders():
        with database() as conn:
            rows, _ = find(conn, None)
        return jsonify({"ok": True, "customers": rows})

    @bp.post("/api/reminders/generate")
    def api_generate():
        with database() as conn:
            payload, c, problem = checked(conn)
        if problem:
            return problem
        return jsonify({"ok": True, **reminders.generate(c, payload["kind"], payload["language"], shop_name())})

    @bp.post("/api/reminders/open")
    def api_open():
        with database() as conn:
            payload, c, problem = checked(conn)
            if problem:
                return problem
            message = str(payload.get("message") or "").strip()
            if not message or len(message) > 1000:
                return error("Message must be 1 to 1000 characters.")
            last = c["last_opened"][payload["kind"]]
            if last and not payload.get("repeat"):
                return jsonify({"ok": False, "repeat": True,
                                "message": f"This reminder was already opened on {last}. Open it again?"}), 409
            url = reminders.open_whatsapp(conn, c, payload["kind"], payload["language"], message)
        return jsonify({"ok": True, "url": url})

    @bp.post("/api/reminders/preference")
    def api_preference():
        payload = body()
        with database() as conn:
            _, c = find(conn, payload.get("order_id"))
            lang = payload.get("language")
            if not c or not c["number"] or lang not in LANGUAGES:
                return error("Preference could not be saved.")
            reminders.save_preference(conn, c["number"], bool(payload.get("opted_out")), lang)
        return jsonify({"ok": True})

    app.register_blueprint(bp)

    @app.context_processor
    def ai_context():
        if request.endpoint not in {"dashboard", "order_new", "ai.reminders_page"}:
            return {}
        lang = language()
        return {"ai_lang": lang, "ai_languages": LANGUAGES, "ai_enabled": llm.enabled()}

    # --- Duplicate guard: only affects forms filled by AI voice entry ---
    def voice_token():
        if request.endpoint == "order_new" and request.method == "POST":
            return (request.form.get("voice_order_token") or "")[:64]
        return ""

    @app.before_request
    def block_repeat_voice_order():
        token = voice_token()
        if not token:
            return None
        with database() as conn:
            try:
                conn.execute("INSERT INTO ai_voice_tokens (token, created_at) VALUES (?, ?)",
                             (token, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                conn.commit()
            except Exception as exc:
                if "integrity" not in type(exc).__name__.lower():
                    log.error("Voice token check failed: %s", type(exc).__name__)
                    return None
                return redirect(url_for("orders"))

    @app.after_request
    def after(response):
        if request.method != "POST" or (request.endpoint or "").startswith("ai."):
            return response
        try:
            token = voice_token()
            with database() as conn:
                if token and response.status_code != 302:  # not saved: allow resubmission
                    conn.execute("DELETE FROM ai_voice_tokens WHERE token = ?", (token,))
                    conn.commit()
                data.sync_payments(conn, get_setting, set_setting)
        except Exception as exc:  # never break an existing request
            log.error("Post-request AI hook failed: %s", type(exc).__name__)
        return response
