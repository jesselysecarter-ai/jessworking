CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('target', 'prospect')),
    industry TEXT,
    notes TEXT,
    stability_score REAL,
    growth_score REAL,
    brand_equity_score REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alumni (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    full_name TEXT NOT NULL,
    linkedin_url TEXT,
    current_title TEXT,
    connection_context TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alumni_education (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER NOT NULL REFERENCES alumni(id),
    school TEXT NOT NULL,
    degree TEXT,
    grad_year INTEGER
);

CREATE TABLE IF NOT EXISTS alumni_experience (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER NOT NULL REFERENCES alumni(id),
    company_name TEXT NOT NULL,
    title TEXT,
    start_date TEXT,
    end_date TEXT
);

CREATE TABLE IF NOT EXISTS screenshots (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER REFERENCES alumni(id),
    company_id INTEGER REFERENCES companies(id),
    file_path TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    raw_extracted_json TEXT,
    extraction_status TEXT NOT NULL CHECK (extraction_status IN ('pending', 'parsed', 'reviewed', 'error')),
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS resume (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    raw_text TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ranking_weights (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weight_fit REAL NOT NULL DEFAULT 0.3333,
    weight_stability_growth REAL NOT NULL DEFAULT 0.3333,
    weight_brand_equity REAL NOT NULL DEFAULT 0.3334
);

INSERT OR IGNORE INTO ranking_weights (id, weight_fit, weight_stability_growth, weight_brand_equity)
VALUES (1, 0.3333, 0.3333, 0.3334);

CREATE TABLE IF NOT EXISTS outreach_drafts (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER NOT NULL REFERENCES alumni(id),
    tone_note TEXT,
    draft_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach_status (
    alum_id INTEGER PRIMARY KEY REFERENCES alumni(id),
    status TEXT NOT NULL DEFAULT 'not_sent' CHECK (status IN ('not_sent', 'sent', 'replied', 'interview')),
    sent_at TEXT,
    replied_at TEXT,
    interview_at TEXT,
    updated_at TEXT NOT NULL
);
