-- Removes only the AI add-on tables (their history is lost).
IF OBJECT_ID('ai_payment_snapshot', 'U') IS NOT NULL DROP TABLE ai_payment_snapshot;
IF OBJECT_ID('ai_payment_events', 'U') IS NOT NULL DROP TABLE ai_payment_events;
IF OBJECT_ID('ai_reminder_history', 'U') IS NOT NULL DROP TABLE ai_reminder_history;
IF OBJECT_ID('ai_customer_prefs', 'U') IS NOT NULL DROP TABLE ai_customer_prefs;
IF OBJECT_ID('ai_voice_tokens', 'U') IS NOT NULL DROP TABLE ai_voice_tokens;
