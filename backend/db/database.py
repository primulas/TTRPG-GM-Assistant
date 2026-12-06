import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from dotenv import load_dotenv
from services.app_paths import get_app_paths

load_dotenv()

_paths = get_app_paths()
_paths.ensure_dirs()
DEFAULT_DB_PATH = _paths.db_path.replace("\\", "/")
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH}")

connect_args = {}
if DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False, "timeout": 30}

engine = create_engine(DATABASE_URL, connect_args=connect_args)

# Configure SQLite WAL mode and busy timeout for concurrent read/write safety
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    if DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def migrate_db_columns():
    """Safely adds missing columns to existing SQLite database tables."""
    if not DATABASE_URL.startswith("sqlite"):
        return
        
    try:
        import db.models  # Register all models on Base metadata
        Base.metadata.create_all(bind=engine)
    except Exception as e:
        print(f"[Database] Table creation note: {e}")

    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///./", "").replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
        
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    def table_exists(tbl_name: str) -> bool:
        cursor.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl_name,))
        return cursor.fetchone() is not None
    
    # Check campaigns table columns
    if table_exists("campaigns"):
        cursor.execute("PRAGMA table_info(campaigns)")
        cols = [col[1] for col in cursor.fetchall()]
        if "discord_speaker_mappings" not in cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN discord_speaker_mappings JSON")
            print("[Database Migration] Added discord_speaker_mappings column to campaigns table.")
        if "world_map_url" not in cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN world_map_url TEXT")
            print("[Database Migration] Added world_map_url column to campaigns table.")
        if "extracted_map_data" not in cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN extracted_map_data TEXT")
            print("[Database Migration] Added extracted_map_data column to campaigns table.")
        
        if "gemini_api_key" not in cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN gemini_api_key VARCHAR")
            print("[Database Migration] Added gemini_api_key column to campaigns table.")
        if "llm_provider" not in cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN llm_provider VARCHAR DEFAULT 'gemini'")
            print("[Database Migration] Added llm_provider column to campaigns table.")
        if "discord_bot_token" not in cols:
            cursor.execute("ALTER TABLE campaigns ADD COLUMN discord_bot_token VARCHAR")
            print("[Database Migration] Added discord_bot_token column to campaigns table.")
        conn.commit()
        
    # Check session_logs table columns
    if table_exists("session_logs"):
        cursor.execute("PRAGMA table_info(session_logs)")
        s_cols = [col[1] for col in cursor.fetchall()]
        if "is_draft" not in s_cols:
            cursor.execute("ALTER TABLE session_logs ADD COLUMN is_draft BOOLEAN DEFAULT 0")
        if "audio_file_path" not in s_cols:
            cursor.execute("ALTER TABLE session_logs ADD COLUMN audio_file_path TEXT")
        if "transcription_status" not in s_cols:
            cursor.execute("ALTER TABLE session_logs ADD COLUMN transcription_status TEXT DEFAULT 'completed'")
        if "transcription_progress" not in s_cols:
            cursor.execute("ALTER TABLE session_logs ADD COLUMN transcription_progress INTEGER DEFAULT 100")
            print("[Database Migration] Added audio transcription columns to session_logs table.")

    # Check players table columns
    if table_exists("players"):
        cursor.execute("PRAGMA table_info(players)")
        p_cols = [col[1] for col in cursor.fetchall()]
        if "race" not in p_cols:
            cursor.execute("ALTER TABLE players ADD COLUMN race TEXT")
        if "subclasses" not in p_cols:
            cursor.execute("ALTER TABLE players ADD COLUMN subclasses TEXT")
        if "discord_handle" not in p_cols:
            cursor.execute("ALTER TABLE players ADD COLUMN discord_handle TEXT")

    # Check entities table columns
    if table_exists("entities"):
        cursor.execute("PRAGMA table_info(entities)")
        e_cols = [col[1] for col in cursor.fetchall()]
        if "is_major" not in e_cols:
            cursor.execute("ALTER TABLE entities ADD COLUMN is_major BOOLEAN DEFAULT 0")
        if "description" not in e_cols:
            cursor.execute("ALTER TABLE entities ADD COLUMN description TEXT")
            print("[Database Migration] Added description column to entities table.")

    # Check companions table columns
    if table_exists("companions"):
        cursor.execute("PRAGMA table_info(companions)")
        comp_cols = [col[1] for col in cursor.fetchall()]
        if "is_major" not in comp_cols:
            cursor.execute("ALTER TABLE companions ADD COLUMN is_major BOOLEAN DEFAULT 0")

    # Check story_nodes table columns
    if table_exists("story_nodes"):
        cursor.execute("PRAGMA table_info(story_nodes)")
        sn_cols = [col[1] for col in cursor.fetchall()]
        if "is_major" not in sn_cols:
            cursor.execute("ALTER TABLE story_nodes ADD COLUMN is_major BOOLEAN DEFAULT 0")

    # Check chat_messages table columns
    if table_exists("chat_messages"):
        cursor.execute("PRAGMA table_info(chat_messages)")
        cm_cols = [col[1] for col in cursor.fetchall()]
        if "error_details" not in cm_cols:
            cursor.execute("ALTER TABLE chat_messages ADD COLUMN error_details TEXT")

    # Check rulebook_sections table columns
    if table_exists("rulebook_sections"):
        cursor.execute("PRAGMA table_info(rulebook_sections)")
        rs_cols = [col[1] for col in cursor.fetchall()]
        if "content_html" not in rs_cols:
            cursor.execute("ALTER TABLE rulebook_sections ADD COLUMN content_html TEXT")

    conn.commit()
    conn.close()

def init_db():
    migrate_db_columns()

