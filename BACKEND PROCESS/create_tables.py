from sqlalchemy import text
from database.connection import engine, Base
from database.models import User, AuditLog, Feedback, ChatSession, ChatMessage, PDFDocument
from data_governance.governance_model import GovernancePolicy


def _migrate_column(conn, table_name: str, old_col: str, new_col: str, col_type: str, default_val: str | None = None):
    """Safely rename legacy column (college/department/year) to school column (school_name/standard/section)."""
    cols_res = conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :tbl"
        ),
        {"tbl": table_name},
    )
    existing_cols = {row[0] for row in cols_res}

    if old_col in existing_cols and new_col not in existing_cols:
        conn.execute(text(f"ALTER TABLE {table_name} RENAME COLUMN {old_col} TO {new_col};"))
        print(f"  ✓ Renamed {table_name}.{old_col} -> {new_col}")
    elif old_col in existing_cols and new_col in existing_cols:
        conn.execute(
            text(
                f"UPDATE {table_name} SET {new_col} = {old_col} "
                f"WHERE ({new_col} IS NULL OR {new_col} = '' OR {new_col} = 'ALL') "
                f"AND {old_col} IS NOT NULL AND {old_col} <> '';"
            )
        )
        conn.execute(text(f"ALTER TABLE {table_name} DROP COLUMN IF EXISTS {old_col};"))
        print(f"  ✓ Merged & dropped legacy column {table_name}.{old_col} -> {new_col}")
    elif new_col not in existing_cols:
        default_clause = f" DEFAULT '{default_val}'" if default_val is not None else ""
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {new_col} {col_type}{default_clause};"))
        print(f"  ✓ Added {table_name}.{new_col}")

    if default_val is not None:
        conn.execute(
            text(f"ALTER TABLE {table_name} ALTER COLUMN {new_col} SET DEFAULT '{default_val}';")
        )
        conn.execute(
            text(f"UPDATE {table_name} SET {new_col} = '{default_val}' WHERE {new_col} IS NULL;")
        )


def run_migrations():
    print("⏳ Running database schema migrations (School-only mode)...")
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as create_err:
        print(f"⚠️ Base create_all note: {create_err}")

    try:
        with engine.connect() as conn:
            # Rename / ensure school columns on users & pdf_documents
            _migrate_column(conn, "users", "college", "school_name", "VARCHAR(150)")
            _migrate_column(conn, "users", "department", "standard", "VARCHAR(100)")
            _migrate_column(conn, "users", "year", "section", "VARCHAR(50)")

            _migrate_column(conn, "pdf_documents", "college", "school_name", "VARCHAR(150)", "ALL")
            _migrate_column(conn, "pdf_documents", "department", "standard", "VARCHAR(100)", "ALL")
            _migrate_column(conn, "pdf_documents", "year", "section", "VARCHAR(50)", "ALL")

            extra_queries = [
                "ALTER TABLE feedback ADD COLUMN IF NOT EXISTS modified_answer TEXT;",
                "ALTER TABLE pdf_documents ADD COLUMN IF NOT EXISTS uploaded_by VARCHAR(150);",
            ]
            for q in extra_queries:
                try:
                    conn.execute(text(q))
                    print(f"  ✓ {q}")
                except Exception as q_err:
                    print(f"  ⚠️ Note on query '{q}': {q_err}")

            # Reset serial primary key sequences to prevent duplicate-key insert failures
            for tbl in ["users", "pdf_documents", "audit_logs", "feedback", "chat_sessions", "chat_messages"]:
                try:
                    conn.execute(
                        text(
                            f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), "
                            f"COALESCE((SELECT MAX(id) FROM {tbl}), 0) + 1, false);"
                        )
                    )
                except Exception:
                    pass

            conn.commit()
        print("✅ DATABASE TABLES AND COLUMNS MIGRATED SUCCESSFULLY!")
    except Exception as e:
        print(f"⚠️ DB Migration warning: {e}")


if __name__ == "__main__":
    run_migrations()
