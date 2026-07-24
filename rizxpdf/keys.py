import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class ApiKeyRecord:
    id: str
    name: str
    key_prefix: str
    enabled: bool
    created_at: str
    last_used_at: str | None
    disabled_at: str | None = None
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


class ApiKeyStore:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def init_db(self) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    key_hash TEXT NOT NULL UNIQUE,
                    key_prefix TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT
                )
                """
            )

    def create_key(self, name: str) -> tuple[str, ApiKeyRecord]:
        raw_key = f"rxpdf_{secrets.token_urlsafe(32)}"
        key_prefix = raw_key[:14]
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO api_keys (name, key_hash, key_prefix, enabled, created_at)
                VALUES (?, ?, ?, 1, ?)
                """,
                (name, hash_api_key(raw_key), key_prefix, _utc_now()),
            )
            record = self.get_by_id(cursor.lastrowid, connection)
        return raw_key, record

    def get_by_id(self, key_id: int | str, connection: sqlite3.Connection | None = None) -> ApiKeyRecord:
        owns_connection = connection is None
        connection = connection or self.connect()
        try:
            row = connection.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()
            if row is None:
                raise KeyError(f"API key id {key_id} was not found")
            return self._row_to_record(row)
        finally:
            if owns_connection:
                connection.close()

    def authenticate(self, api_key: str) -> ApiKeyRecord | None:
        key_hash = hash_api_key(api_key)
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM api_keys WHERE key_hash = ? AND enabled = 1",
                (key_hash,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                (_utc_now(), row["id"]),
            )
            return self._row_to_record(row)

    def list_keys(self) -> list[ApiKeyRecord]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM api_keys ORDER BY id DESC").fetchall()
            return [self._row_to_record(row) for row in rows]

    def set_enabled(self, key_id: int | str, enabled: bool) -> ApiKeyRecord:
        with self.connect() as connection:
            connection.execute("UPDATE api_keys SET enabled = ? WHERE id = ?", (int(enabled), key_id))
            return self.get_by_id(key_id, connection)

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ApiKeyRecord:
        return ApiKeyRecord(
            id=str(row["id"]),
            name=row["name"],
            key_prefix=row["key_prefix"],
            enabled=bool(row["enabled"]),
            created_at=row["created_at"],
            last_used_at=row["last_used_at"],
            disabled_at=None,
            total_calls=0,
            successful_calls=0,
            failed_calls=0,
        )

    def record_usage(
        self,
        api_key_record: ApiKeyRecord,
        *,
        source_url: str | None,
        page_count: int | None,
        image_count: int | None,
        characters: int | None,
        ok: bool,
        error: str | None = None,
    ) -> None:
        return None
