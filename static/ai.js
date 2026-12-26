/* AI add-ons. All dynamic text is inserted with textContent (never as HTML). */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  async function api(url, payload) {
    const options = payload ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : {};
    const res = await fetch(url, options);
    if (res.redirected) throw new Error("Please log in again.");
    const data = await res.json().catch(() => ({ message: "Unexpected server response." }));
    if (!res.ok) throw Object.assign(new Error(data.message), { data });
    return data;
  }
  function list(items) {
    const ul = el("ul");
    items.forEach((text) => ul.appendChild(el("li", text)));
    return ul;
  }

  /* ---------- Dashboard summary ---------- */
  function initSummary() {
    const box = $("ai-summary-body");
    if (!box) return;
    async function load(refresh) {
      box.replaceChildren(el("p", "Loading summary…", "muted"));
      try {
        const d = await api("/ai/api/summary" + (refresh ? "?refresh=1" : ""));
        box.replaceChildren(el("p", d.greeting));
        if (d.empty) return void box.appendChild(el("p", d.empty, "muted"));
        const grid = el("div");
        grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px";
        Object.values(d.sections).forEach((lines) => grid.appendChild(list(lines)));
        box.append(grid, list(d.insights));
        if (d.debtors.length) {
          const more = el("details");
          more.append(el("summary", "Customers with outstanding balances"), list(d.debtors.map((r) => r.name + " — " + r.balance)));
          box.appendChild(more);
        }
        if (d.note) box.appendChild(el("p", d.note, "muted"));
        box.appendChild(el("p", (d.source === "ai" ? "Insights written by AI" : "Rule-based insights") + " · " + d.generated_at, "muted"));
      } catch (err) {
        box.replaceChildren(el("p", err.message || "Could not load the summary.", "alert"));
      }
    }
    $("ai-summary-refresh").addEventListener("click", () => load(true));
    $("ai-language").addEventListener("change", async (e) => {
      await api("/ai/api/language", { language: e.target.value });
      load(true);
    });
    load(false);
  }

  /* ---------- Voice order: fills the existing form; the owner still presses Save ---------- */
  function initVoice() {
    const panel = $("ai-voice-panel");
    if (!panel) return;
    const form = document.querySelector("form");
    const text = $("ai-voice-text");
    const status = $("ai-voice-status");
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    let recognition = null;
    const say = (message) => { status.textContent = message; };
    const fire = (node, ...types) => types.forEach((t) => node.dispatchEvent(new Event(t, { bubbles: true })));
    function set(node, value, ...types) {
      if (!node) return;
      node.value = String(value);
      fire(node, ...(types.length ? types : ["input", "change"]));
    }

    $("ai-voice-open").addEventListener("click", () => { panel.hidden = !panel.hidden; });
    const mic = $("ai-voice-mic");
    if (!Speech) {
      mic.disabled = true;
      say("Speech recognition is not supported in this browser. Type the order instead.");
    }
    mic.addEventListener("click", () => {
      if (recognition) return void recognition.stop();
      recognition = new Speech();
      recognition.lang = $("ai-voice-lang").value;
      recognition.continuous = true;
      recognition.onresult = (event) => {
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          if (event.results[i].isFinal) text.value = (text.value + " " + event.results[i][0].transcript).trim();
        }
      };
      recognition.onerror = (event) => say("Microphone problem: " + event.error + ". You can type instead.");
      recognition.onend = () => { recognition = null; mic.textContent = "Start speaking"; };
      recognition.start();
      mic.textContent = "Stop";
      say("Listening…");
    });

    function fill(d) {
      const match = d.matches.length === 1 ? d.matches[0] : null;
      set(form.querySelector('[name="name"]'), d.customer_name || (match && match.name) || "");
      set(form.querySelector('[name="phone"]'), d.phone || (match && match.phone) || "", "input", "blur");
      const listNode = $("measurement-list");
      const add = document.querySelector('.add-measure[data-target="measurement-list"]');
      if (listNode && d.items.length) {
        while (listNode.querySelectorAll(".measurement-block").length < d.items.length && add) add.click();
        const blocks = listNode.querySelectorAll(".measurement-block");
        d.items.forEach((item, i) => {
          const block = blocks[i];
          if (!block) return;
          const q = (s) => block.querySelector(s);
          if (item.category_id) set(q('[name="measure_category_id"]'), item.category_id, "change");
          if (item.subcategory_id) set(q('[name="measure_subcategory_id"]'), item.subcategory_id, "change");
          set(q('[name="measure_qty"]'), item.quantity);
          if (item.delivery_date) set(q('[name="measure_delivery_date"]'), item.delivery_date);
        });
      }
      if (d.total_amount) set($("order-amount-input"), d.total_amount);
      if (d.advance_amount) set(form.querySelector('[name="advance_amount"]'), d.advance_amount);
      let token = form.querySelector('[name="voice_order_token"]');
      if (!token) {
        token = el("input");
        token.type = "hidden";
        token.name = "voice_order_token";
        form.appendChild(token);
      }
      token.value = Date.now().toString(36) + Math.random().toString(36).slice(2);
    }

    function report(d) {
      const out = $("ai-voice-result");
      const lines = [
        "Customer: " + (d.customer_name || "—") + (d.matches.length === 1 ? " (existing)" : ""),
        ...d.items.map((i) => i.quantity + " × " + i.garment + ", delivery " + (i.delivery_date || "—")),
        "Total ₹" + d.total_amount + " · Advance ₹" + d.advance_amount + " · Balance ₹" + d.balance,
      ];
      out.replaceChildren(list(lines));
      if (d.missing.length) out.appendChild(el("p", "Please complete: " + d.missing.join(", "), "alert"));
      d.warnings.forEach((w) => out.appendChild(el("p", w, "alert")));
      if (d.matches.length > 1) {
        d.matches.forEach((m) => {
          const pick = el("button", "Use " + m.name + " (" + m.phone + ")", "btn ghost btn-compact");
          pick.type = "button";
          pick.addEventListener("click", () => set(form.querySelector('[name="phone"]'), m.phone, "input", "blur"));
          out.appendChild(pick);
        });
      }
      const shown = parseFloat(($("total-amount-input") || {}).value || "0");
      if (d.total_amount && Math.abs(shown - d.total_amount) > 0.01) {
        out.appendChild(el("p", "The form total is ₹" + shown + " (GST or discount settings). Check before saving.", "alert"));
      }
      out.appendChild(el("p", "Review the form, then press Save order. Nothing has been saved yet.", "muted"));
    }

    $("ai-voice-fill").addEventListener("click", async () => {
      say("Reading the order…");
      try {
        const d = await api("/ai/api/voice/extract", { text: text.value });
        if (d.intent !== "create_order") return say("This does not sound like a new order. Edit the text and try again.");
        fill(d);
        report(d);
        say(d.source === "ai" ? "Extracted by AI." : "Extracted by basic rules (no AI key or AI unavailable).");
      } catch (err) {
        say(err.message);
      }
    });

    form.addEventListener("submit", (event) => {
      if (!form.querySelector('[name="voice_order_token"]')) return;
      // The existing save skips rows without both selections, so block that case here.
      const bad = Array.from(form.querySelectorAll(".measurement-list .measurement-block")).some((b) =>
        !b.querySelector('[name="measure_category_id"]').value || !b.querySelector('[name="measure_subcategory_id"]').value);
      if (bad) {
        event.preventDefault();
        return void alert("Select a category and sub category for every item before saving.");
      }
      const save = form.querySelector('button[type="submit"]');
      setTimeout(() => { if (!event.defaultPrevented) save.disabled = true; }, 0);
    });
  }

  /* ---------- Reminders ---------- */
  function initReminders() {
    const root = $("ai-reminders");
    if (!root) return;
    const wanted = Number(new URLSearchParams(location.search).get("order_id"));
    function select(options, value) {
      const node = el("select");
      options.forEach(([v, label]) => node.appendChild(new Option(label, v, false, v === value)));
      return node;
    }
    function button(label, cls, onClick) {
      const b = el("button", label, "btn btn-compact " + cls);
      b.type = "button";
      b.addEventListener("click", onClick);
      return b;
    }
    function card(c) {
      const box = el("section", undefined, "card");
      box.appendChild(el("h3", c.name + " · " + c.order_no));
      box.appendChild(el("p", c.items + " · " + c.status + (c.due ? " · due " + c.due : "") + (c.overdue ? " (overdue)" : "") + " · balance " + c.balance, "muted"));
      const kind = select(c.kinds.map((k) => [k, k === "payment" ? "Payment reminder" : "Delivery reminder"]), c.kinds[0]);
      const lang = select(Object.entries(JSON.parse(root.dataset.languages)).map(([k, v]) => [k, v.name]), c.language);
      const message = el("textarea");
      message.rows = 4;
      message.placeholder = "Generate a message, then edit it if needed.";
      const note = el("p", "", "muted");
      const history = Object.entries(c.last_opened).filter(([, at]) => at).map(([k, at]) => k + " opened " + at);
      if (history.length) note.textContent = "Recently: " + history.join(", ");
      const stop = el("input");
      stop.type = "checkbox";
      stop.checked = c.opted_out;
      const stopLabel = el("label");
      stopLabel.append(stop, " Do not remind this customer");
      const body = () => ({ order_id: c.order_id, kind: kind.value, language: lang.value });
      const generate = button("Generate", "ghost", async () => {
        note.textContent = "Writing…";
        try {
          const d = await api("/ai/api/reminders/generate", body());
          message.value = d.message;
          note.textContent = d.source === "ai" ? "Written by AI. Please review." : "Standard template.";
        } catch (err) { note.textContent = err.message; }
      });
      async function open(repeat) {
        // Open the tab during the click so pop-up blockers allow it.
        const tab = window.open("", "_blank");
        try {
          const d = await api("/ai/api/reminders/open", { ...body(), message: message.value, repeat });
          if (tab) { tab.opener = null; tab.location = d.url; } else { location.href = d.url; }
          note.textContent = "WhatsApp opened. Press send there; delivery is not confirmed by this app.";
        } catch (err) {
          if (tab) tab.close();
          note.textContent = err.message;
          if (err.data && err.data.repeat && confirm(err.message)) open(true);
        }
      }
      const send = button("Send via WhatsApp", "primary", () => open(false));
      stop.addEventListener("change", async () => {
        try {
          await api("/ai/api/reminders/preference", { order_id: c.order_id, language: lang.value, opted_out: stop.checked });
          load();
        } catch (err) { note.textContent = err.message; }
      });
      generate.disabled = send.disabled = c.opted_out || !c.number;
      if (!c.number) note.textContent = "No valid mobile number on this customer.";
      box.append(kind, lang, generate, message, send, stopLabel, note);
      return box;
    }
    async function load() {
      root.replaceChildren(el("p", "Loading…", "muted"));
      try {
        const d = await api("/ai/api/reminders");
        const rows = wanted ? d.customers.filter((c) => c.order_id === wanted) : d.customers;
        root.replaceChildren(...(rows.length ? rows.map(card) : [el("p", "No reminders are needed right now.", "muted")]));
      } catch (err) {
        root.replaceChildren(el("p", err.message, "alert"));
      }
    }
    load();
  }

  document.addEventListener("DOMContentLoaded", () => { initSummary(); initVoice(); initReminders(); });
})();
