# AI automation add-on

## Before you deploy: problems already in the committed source
These exist without this change and were not modified:
- `templates/order_new.html` calls `stock_sizes()` and `inventory.html` calls `role_can()`, but `app.py` defines neither.
- `inventory.html` links to an `inventory_import_excel` route that does not exist (`/inventory` returns 500 in tests).
- `app.py` has no live `CREATE TABLE` for `vendor_purchase_orders` or `order_material_items`.

The first did not stop `/orders/new` rendering in the comparison run only because the test harness supplies stubs.
Your running copy is probably newer than the repository. Check this before merging, or voice order cannot be used.

## What was built
| Part | Where |
|---|---|
| Daily summary | dashboard card, `ai_features/summary.py` |
| Voice order | New Order page, `ai_features/voice.py` |
| Reminders | `/ai/reminders` (from dashboard and Order List), `ai_features/reminders.py` |

Existing files changed: `app.py` (registration block), `dashboard.html`, `order_new.html`, `orders.html` (one include or button each).
Reused: `get_db`, settings helpers, `find_customer_by_phone`, `normalize_whatsapp_number`, `order_display_id`,
the order form and its Save route, and the login check.

## How the AI works
- LLM (optional) through `AI_*` settings: summary insights, order extraction, reminder wording.
- Summary and reminder calls send no names or phone numbers. Voice extraction sends the dictated text with phone numbers removed.
- Figures come from SQL and Python. Model text containing its own digits is rejected. Numbers written as words are not detected.
- Unusual income or expense: median/MAD robust z-score over 90 days. No model is trained.
- Without a key: rule-based insights, fixed message templates, and a basic English/Tamil parser (no spoken number words for amounts).
- Speech to text: the browser's Web Speech API (typed input always works). No audio reaches this server.

## Business rules
- Income = value of non-cancelled orders by booking date (dashboard rule). Expenses = `expenses` table.
- Balance = total - advance - paid.
- Payments received: the app stores only running totals, so changes are recorded from first use in `ai_payment_events`.
  Earlier balance payments cannot be dated.
- Delivery date = earliest undelivered item date, else the order due date.

## Setup
1. Back up the database.
2. The five `ai_*` tables are created on first use (or run `migrations/001_ai_features.up.sql`).
3. Optionally add the values from `.env.example` to `.env`, then restart. Rebuild the `.exe` with `pyinstaller TailorWebApp.spec`.
4. Rollback: revert the commit, then run the `.down.sql`.

## API (login required; POST needs a JSON body and same origin)
| Method and path | Body |
|---|---|
| GET `/ai/api/summary?refresh=1` | today and month figures, insights |
| POST `/ai/api/language` | `{language: "en"\|"ta"}` |
| POST `/ai/api/voice/extract` | `{text}` (never saves) |
| GET `/ai/api/reminders` | candidates |
| POST `/ai/api/reminders/generate` | `{order_id, kind, language}` |
| POST `/ai/api/reminders/open` | `{order_id, kind, language, message, repeat}` |
| POST `/ai/api/reminders/preference` | `{order_id, language, opted_out}` |

## Manual test checklist
- Dashboard: compare the figures with your own records; switch to Tamil; press Refresh.
- New Order: speak English, Tamil and mixed; check every field; press Save once.
- Reminders: generate, edit, open WhatsApp, check the number and text; try opt-out.

## Test report
`python -m unittest tests.test_ai` (set `FERNET_SECRET` to any value). It runs the real Flask routes on **SQLite**.
Not tested: SQL Server, a live AI provider, microphones or browser JavaScript behaviour, Windows/.exe build.
Original and modified code gave identical statuses on 18 existing pages with the same stubs.
Login, create-order and page rendering are covered; edit order, payment, expense and delivery submissions are not.

## Security notes (existing, please act)
`.env` and `dist*/.env` are committed to GitHub: rotate `FERNET_SECRET` and database credentials.
The default login password and session secret in `app.py` should be changed.
