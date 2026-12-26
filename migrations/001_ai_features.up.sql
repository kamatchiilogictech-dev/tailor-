IF OBJECT_ID('ai_payment_snapshot', 'U') IS NULL CREATE TABLE ai_payment_snapshot (order_id INT NOT NULL PRIMARY KEY, amount DECIMAL(12,2) NOT NULL);
IF OBJECT_ID('ai_payment_events', 'U') IS NULL CREATE TABLE ai_payment_events (id INT IDENTITY(1,1) PRIMARY KEY, order_id INT NOT NULL, amount DECIMAL(12,2) NOT NULL, recorded_at DATETIME2 NOT NULL);
IF OBJECT_ID('ai_reminder_history', 'U') IS NULL CREATE TABLE ai_reminder_history (id INT IDENTITY(1,1) PRIMARY KEY, order_id INT NOT NULL, customer_id INT NOT NULL, kind NVARCHAR(20) NOT NULL, language NVARCHAR(10) NOT NULL, message NVARCHAR(MAX) NOT NULL, opened_at DATETIME2 NOT NULL);
IF OBJECT_ID('ai_customer_prefs', 'U') IS NULL CREATE TABLE ai_customer_prefs (phone NVARCHAR(50) NOT NULL PRIMARY KEY, opted_out BIT NOT NULL, language NVARCHAR(10) NULL);
IF OBJECT_ID('ai_voice_tokens', 'U') IS NULL CREATE TABLE ai_voice_tokens (token NVARCHAR(64) NOT NULL PRIMARY KEY, created_at DATETIME2 NOT NULL);
