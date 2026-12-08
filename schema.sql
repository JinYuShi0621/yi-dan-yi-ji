PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS staff_user (
 id INTEGER PRIMARY KEY, login_name TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
 display_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','manager','reviewer')), enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS activity (
 id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES staff_user(id),
 name TEXT NOT NULL, description TEXT NOT NULL, start_at TEXT NOT NULL, end_at TEXT NOT NULL,
 closed_at TEXT, min_percent INTEGER NOT NULL, max_percent INTEGER NOT NULL, max_qty INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS channel (
 id INTEGER PRIMARY KEY, activity_id INTEGER NOT NULL REFERENCES activity(id), name TEXT NOT NULL,
 shop_type TEXT NOT NULL CHECK(shop_type IN ('自营','第三方')), UNIQUE(activity_id,name)
);
CREATE TABLE IF NOT EXISTS variant (
 id INTEGER PRIMARY KEY, activity_id INTEGER NOT NULL REFERENCES activity(id), name TEXT NOT NULL,
 unit_price INTEGER NOT NULL CHECK(unit_price>=0), UNIQUE(activity_id,name)
);
CREATE TABLE IF NOT EXISTS review_assignment (
 activity_id INTEGER REFERENCES activity(id), reviewer_id INTEGER REFERENCES staff_user(id),
 PRIMARY KEY(activity_id,reviewer_id)
);
CREATE TABLE IF NOT EXISTS submission (
 id INTEGER PRIMARY KEY, activity_id INTEGER NOT NULL REFERENCES activity(id),
 channel_id INTEGER NOT NULL REFERENCES channel(id), order_no TEXT NOT NULL,
 expected_amount INTEGER NOT NULL, paid_amount INTEGER NOT NULL, weibo_name TEXT,
 submitted_at TEXT NOT NULL, status TEXT NOT NULL, anomaly_codes TEXT NOT NULL,
 access_hash TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0,
 UNIQUE(activity_id,channel_id,order_no)
);
CREATE TABLE IF NOT EXISTS submission_line (
 submission_id INTEGER REFERENCES submission(id), variant_id INTEGER REFERENCES variant(id),
 quantity INTEGER NOT NULL CHECK(quantity>0), PRIMARY KEY(submission_id,variant_id)
);
CREATE TABLE IF NOT EXISTS review_record (
 id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL REFERENCES submission(id),
 reviewer_id INTEGER NOT NULL REFERENCES staff_user(id), reviewed_at TEXT NOT NULL,
 result TEXT NOT NULL, opinion TEXT NOT NULL, before_values TEXT, after_values TEXT
);
CREATE TABLE IF NOT EXISTS appeal (
 id INTEGER PRIMARY KEY, submission_id INTEGER UNIQUE NOT NULL REFERENCES submission(id),
 original_review_id INTEGER NOT NULL REFERENCES review_record(id), reason TEXT NOT NULL,
 submitted_at TEXT NOT NULL, result TEXT NOT NULL DEFAULT '待处理',
 resolver_id INTEGER REFERENCES staff_user(id), resolved_at TEXT, opinion TEXT
);
CREATE TABLE IF NOT EXISTS evidence_file (
 id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL REFERENCES submission(id),
 appeal_id INTEGER REFERENCES appeal(id), kind TEXT NOT NULL, storage_key TEXT UNIQUE NOT NULL,
 mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE IF NOT EXISTS rate_limit (
 client_key TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS queue_idx ON submission(activity_id,status,submitted_at);
CREATE INDEX IF NOT EXISTS audit_idx ON review_record(submission_id,id);
