import os
import sqlite3
import json
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))
from engine.cleaner import clean_statute_dict
from engine.lint_corpus import lint_statute

DB_PATH = Path("data/nigerian_law.db")
APP_STATE_DB_PATH = Path(os.environ.get("JURISNG_APP_DB_PATH", "data/app_state.db"))
JSON_DIR = Path("data/json_laws")


def preserve_feedback_submissions():
    """Migrate any feedback_submissions rows from statutory DB to app_state.db before rebuild."""
    if not DB_PATH.exists():
        return
    src = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        has_table = src.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='feedback_submissions';"
        ).fetchone()
        if not has_table:
            return
        rows = src.execute(
            "SELECT name, email, category, statute_reference, message, created_at, email_sent, resend_id, error_log "
            "FROM feedback_submissions ORDER BY id;"
        ).fetchall()
        if not rows:
            return
        APP_STATE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        dst = sqlite3.connect(APP_STATE_DB_PATH)
        dst.execute("""
        CREATE TABLE IF NOT EXISTS feedback_submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            email TEXT NOT NULL,
            category TEXT NOT NULL,
            statute_reference TEXT,
            message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            email_sent INTEGER DEFAULT 0,
            resend_id TEXT,
            error_log TEXT
        );
        """)
        migrated = 0
        for row in rows:
            exists = dst.execute(
                "SELECT 1 FROM feedback_submissions WHERE email = ? AND created_at = ? AND message = ? LIMIT 1;",
                (row[1], row[5], row[4]),
            ).fetchone()
            if not exists:
                dst.execute(
                    "INSERT INTO feedback_submissions (name, email, category, statute_reference, message, created_at, email_sent, resend_id, error_log) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                    row,
                )
                migrated += 1
        dst.commit()
        dst.close()
        if migrated:
            print(f"[*] Preserved {migrated} feedback submission(s) into {APP_STATE_DB_PATH}")
    finally:
        src.close()


def init_db():
    json_files = sorted(list(JSON_DIR.glob("*.json")))
    print(f"[*] Running automated Quality Assurance Gate across {len(json_files)} statutory files...")
    all_errors = []
    for jf in json_files:
        errors = lint_statute(jf)
        if errors:
            all_errors.extend(errors)
    if all_errors:
        print(f"[x] ERROR: Database rebuild aborted! {len(all_errors)} Corpus Invariant violations detected:")
        for err in all_errors[:15]:
            print(f"    - {err}")
        sys.exit(1)
    print(f"[+] QA Gate Passed: All {len(json_files)} statutes meet 100% Corpus Invariants.")

    if DB_PATH.exists():
        preserve_feedback_submissions()
        DB_PATH.unlink()
        print(f"[*] Rebuilding database at {DB_PATH}...")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Relational Tables
    cursor.execute("""
    CREATE TABLE statutes (
        statute_id TEXT PRIMARY KEY,
        short_title TEXT NOT NULL,
        year INTEGER,
        jurisdiction TEXT,
        total_sections INTEGER
    );
    """)

    cursor.execute("""
    CREATE TABLE sections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        statute_id TEXT NOT NULL,
        section_number TEXT NOT NULL,
        section_title TEXT NOT NULL,
        part TEXT,
        full_text TEXT NOT NULL,
        searchable_chunk TEXT NOT NULL,
        FOREIGN KEY (statute_id) REFERENCES statutes(statute_id)
    );
    """)

    # Standalone FTS5 Virtual Table (Self-Contained Storage)
    cursor.execute("""
    CREATE VIRTUAL TABLE sections_fts USING fts5(
        statute_title,
        section_number,
        section_title,
        part,
        full_text,
        tokenize='porter unicode61'
    );
    """)

    json_files = sorted(list(JSON_DIR.glob("*.json")))
    print(f"[*] Ingesting & auto-cleaning {len(json_files)} statutory files into SQLite + FTS5...")

    total_statutes = 0
    total_sections = 0
    auto_cleaned_statutes = 0

    for jf in json_files:
        with open(jf, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Automatic cleaning step for any new or modified articles
        data, cleaned_count = clean_statute_dict(data)
        if cleaned_count > 0:
            with open(jf, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            auto_cleaned_statutes += 1
            print(f"    [✨ Auto-Cleaned: {cleaned_count} sections with extraction artifacts in {jf.name}]")

        statute_id = data.get("statute_id", jf.stem)
        short_title = data.get("short_title", data.get("statute_title", jf.stem))
        year = data.get("year", None)
        jurisdiction = data.get("jurisdiction", "Federal Republic of Nigeria")
        sections = data.get("sections", [])

        cursor.execute("""
        INSERT INTO statutes (statute_id, short_title, year, jurisdiction, total_sections)
        VALUES (?, ?, ?, ?, ?);
        """, (statute_id, short_title, year, jurisdiction, len(sections)))

        for s in sections:
            sec_num = str(s.get("section_number", ""))
            sec_title = s.get("section_title", s.get("title", ""))
            part = s.get("part", "")
            full_text = s.get("full_text", s.get("content", ""))
            searchable_chunk = s.get("searchable_chunk", f"{short_title} Sec {sec_num}: {sec_title}. {full_text[:200]}")

            # Insert into relational table
            cursor.execute("""
            INSERT INTO sections (statute_id, section_number, section_title, part, full_text, searchable_chunk)
            VALUES (?, ?, ?, ?, ?, ?);
            """, (statute_id, sec_num, sec_title, part, full_text, searchable_chunk))

            # Insert directly into FTS5 index table
            cursor.execute("""
            INSERT INTO sections_fts (statute_title, section_number, section_title, part, full_text)
            VALUES (?, ?, ?, ?, ?);
            """, (short_title, sec_num, sec_title, part, full_text))

        total_statutes += 1
        total_sections += len(sections)
        print(f"    [+] Indexed: {short_title} ({len(sections)} sections)")

    conn.commit()
    conn.close()

    print("\n" + "=" * 80)
    print(f"[✓] DATABASE & FTS5 INDEX REBUILT SUCCESSFULLY!")
    print(f"    • Database File: {DB_PATH}")
    print(f"    • Total Statutes: {total_statutes}")
    print(f"    • Total Indexed Sections: {total_sections}")
    print("=" * 80)

if __name__ == "__main__":
    init_db()
