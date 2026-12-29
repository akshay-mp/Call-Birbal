from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from birbal_backend.models import (
    CallAnalyticsRecord,
    CallSession,
    Reminder,
    ReminderOccurrence,
    UserProfile,
    VaultDocument,
)
from birbal_backend.phone import normalize_phone
from birbal_backend.storage import _match_docs_for_query, normalize_title

_CALL_SESSION_TTL_SECONDS = 24 * 3600
_ALLOWED_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/markdown": ".md",
}

CommitFn = Callable[[], Awaitable[Any]]


def _safe_ext(filename: str, mime_type: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext in {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".txt", ".md"}:
        return ".jpg" if ext == ".jpeg" else ext
    return _ALLOWED_EXT.get(mime_type.lower().split(";")[0].strip(), ".bin")


class SqliteStore:
    """Single-writer SQLite + local/Modal-Volume file store implementing Birbal Store protocol."""

    def __init__(
        self,
        data_dir: str = "./data",
        commit_fn: CommitFn | None = None,
    ) -> None:
        self._data_dir = Path(data_dir)
        self._uploads_dir = self._data_dir / "uploads"
        self._db_path = self._data_dir / "birbal.db"
        self._commit_fn = commit_fn
        self._lock = asyncio.Lock()

        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._uploads_dir.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode=DELETE;
            PRAGMA foreign_keys=ON;
            PRAGMA busy_timeout=5000;

            CREATE TABLE IF NOT EXISTS users (
                phone TEXT PRIMARY KEY,
                caller_name TEXT NOT NULL,
                preferred_language TEXT NOT NULL DEFAULT '',
                daily_quota_minutes_override REAL,
                quiet_start_ist TEXT NOT NULL DEFAULT '22:00',
                quiet_end_ist TEXT NOT NULL DEFAULT '07:00',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vault_docs (
                doc_id TEXT PRIMARY KEY,
                phone TEXT NOT NULL,
                title TEXT NOT NULL,
                norm_title TEXT NOT NULL,
                content TEXT NOT NULL,
                tags_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'verified',
                source_file_id TEXT NOT NULL DEFAULT '',
                source_filename TEXT NOT NULL DEFAULT '',
                source_mime TEXT NOT NULL DEFAULT '',
                ocr_raw_text TEXT NOT NULL DEFAULT '',
                suggested_reminders_json TEXT NOT NULL DEFAULT '[]',
                verified_by TEXT NOT NULL DEFAULT '',
                verified_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_vault_phone_status
                ON vault_docs(phone, status);
            CREATE INDEX IF NOT EXISTS idx_vault_norm_title
                ON vault_docs(norm_title, status);

            CREATE TABLE IF NOT EXISTS daily_quota (
                phone TEXT NOT NULL,
                date_ist TEXT NOT NULL,
                total_seconds REAL NOT NULL DEFAULT 0.0,
                PRIMARY KEY (phone, date_ist)
            );

            CREATE TABLE IF NOT EXISTS quota_dedupe (
                date_ist TEXT NOT NULL,
                call_id TEXT NOT NULL,
                phone TEXT NOT NULL,
                PRIMARY KEY (date_ist, call_id)
            );

            CREATE TABLE IF NOT EXISTS call_sessions (
                call_id TEXT PRIMARY KEY,
                phone TEXT NOT NULL,
                preferred_language TEXT NOT NULL DEFAULT '',
                last_document_title TEXT NOT NULL DEFAULT '',
                created_at_epoch REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS analytics (
                dedupe_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_analytics_recorded
                ON analytics(recorded_at DESC);

            CREATE TABLE IF NOT EXISTS web_cache (
                cache_key TEXT PRIMARY KEY,
                answer TEXT NOT NULL,
                expires_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS files (
                file_id TEXT PRIMARY KEY,
                rel_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reminders (
                reminder_id TEXT PRIMARY KEY,
                phone TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                recurrence TEXT NOT NULL,
                time_ist TEXT NOT NULL,
                days_of_week_json TEXT NOT NULL DEFAULT '[]',
                once_date_ist TEXT NOT NULL DEFAULT '',
                end_date_ist TEXT NOT NULL DEFAULT '',
                next_run_at_epoch REAL,
                source_doc_id TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT 'caretaker',
                allow_quiet_hours INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reminders_due
                ON reminders(active, next_run_at_epoch);

            CREATE TABLE IF NOT EXISTS reminder_occurrences (
                occurrence_id TEXT PRIMARY KEY,
                reminder_id TEXT NOT NULL,
                phone TEXT NOT NULL,
                scheduled_for_ist TEXT NOT NULL,
                status TEXT NOT NULL,
                attempt_count INTEGER NOT NULL DEFAULT 1,
                sarvam_attempt_id TEXT NOT NULL DEFAULT '',
                interaction_id TEXT NOT NULL DEFAULT '',
                retry_at_epoch REAL,
                outcome_summary TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_occ_retry
                ON reminder_occurrences(status, retry_at_epoch);
            CREATE INDEX IF NOT EXISTS idx_occ_phone
                ON reminder_occurrences(phone, updated_at DESC);
            """
        )
        self._conn.commit()

    async def _maybe_commit(self) -> None:
        if self._commit_fn is not None:
            await self._commit_fn()

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> UserProfile:
        return UserProfile(
            phone=row["phone"],
            caller_name=row["caller_name"],
            preferred_language=row["preferred_language"],
            daily_quota_minutes_override=row["daily_quota_minutes_override"],
            quiet_start_ist=row["quiet_start_ist"],
            quiet_end_ist=row["quiet_end_ist"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_doc(row: sqlite3.Row) -> VaultDocument:
        return VaultDocument(
            doc_id=row["doc_id"],
            phone=row["phone"],
            title=row["title"],
            content=row["content"],
            tags=json.loads(row["tags_json"] or "[]"),
            status=row["status"],
            source_file_id=row["source_file_id"],
            source_filename=row["source_filename"],
            source_mime=row["source_mime"],
            ocr_raw_text=row["ocr_raw_text"],
            suggested_reminders=json.loads(row["suggested_reminders_json"] or "[]"),
            verified_by=row["verified_by"],
            verified_at=row["verified_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_reminder(row: sqlite3.Row) -> Reminder:
        return Reminder(
            reminder_id=row["reminder_id"],
            phone=row["phone"],
            title=row["title"],
            message=row["message"],
            recurrence=row["recurrence"],
            time_ist=row["time_ist"],
            days_of_week=json.loads(row["days_of_week_json"] or "[]"),
            once_date_ist=row["once_date_ist"],
            end_date_ist=row["end_date_ist"],
            next_run_at_epoch=row["next_run_at_epoch"],
            source_doc_id=row["source_doc_id"],
            created_by=row["created_by"],
            allow_quiet_hours=bool(row["allow_quiet_hours"]),
            active=bool(row["active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_occurrence(row: sqlite3.Row) -> ReminderOccurrence:
        return ReminderOccurrence(
            occurrence_id=row["occurrence_id"],
            reminder_id=row["reminder_id"],
            phone=row["phone"],
            scheduled_for_ist=row["scheduled_for_ist"],
            status=row["status"],
            attempt_count=int(row["attempt_count"]),
            sarvam_attempt_id=row["sarvam_attempt_id"],
            interaction_id=row["interaction_id"],
            retry_at_epoch=row["retry_at_epoch"],
            outcome_summary=row["outcome_summary"],
            updated_at=row["updated_at"],
        )

    # --- Users ---
    async def get_user(self, phone: str) -> UserProfile | None:
        norm = normalize_phone(phone)
        async with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE phone = ?", (norm,)).fetchone()
        return self._row_to_user(row) if row else None

    async def list_users(self) -> list[UserProfile]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM users ORDER BY LOWER(caller_name), phone"
            ).fetchall()
        return [self._row_to_user(r) for r in rows]

    async def upsert_user(self, user: UserProfile) -> UserProfile:
        norm = normalize_phone(user.phone)
        stored = user.model_copy(update={"phone": norm})
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO users (
                    phone, caller_name, preferred_language, daily_quota_minutes_override,
                    quiet_start_ist, quiet_end_ist, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(phone) DO UPDATE SET
                    caller_name = excluded.caller_name,
                    preferred_language = excluded.preferred_language,
                    daily_quota_minutes_override = excluded.daily_quota_minutes_override,
                    quiet_start_ist = excluded.quiet_start_ist,
                    quiet_end_ist = excluded.quiet_end_ist,
                    updated_at = excluded.updated_at
                """,
                (
                    stored.phone,
                    stored.caller_name,
                    stored.preferred_language,
                    stored.daily_quota_minutes_override,
                    stored.quiet_start_ist,
                    stored.quiet_end_ist,
                    stored.updated_at,
                ),
            )
            self._conn.commit()
        await self._maybe_commit()
        return stored

    async def delete_user(self, phone: str) -> bool:
        norm = normalize_phone(phone)
        async with self._lock:
            cur = self._conn.execute("DELETE FROM users WHERE phone = ?", (norm,))
            self._conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            await self._maybe_commit()
        return deleted

    # --- Vault Documents (verified-only by default for voice agent) ---
    async def list_vault_docs(
        self,
        phone: str | None = None,
        include_drafts: bool = False,
    ) -> list[VaultDocument]:
        clauses: list[str] = []
        params: list[Any] = []
        if phone:
            clauses.append("phone = ?")
            params.append(normalize_phone(phone))
        if not include_drafts:
            clauses.append("status = 'verified'")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM vault_docs {where} ORDER BY LOWER(title)"
        async with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_doc(r) for r in rows]

    async def get_vault_doc_by_id(self, doc_id: str) -> VaultDocument | None:
        async with self._lock:
            row = self._conn.execute(
                "SELECT * FROM vault_docs WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
        return self._row_to_doc(row) if row else None

    async def upsert_vault_doc(self, doc: VaultDocument) -> VaultDocument:
        norm_phone = normalize_phone(doc.phone)
        norm_t = normalize_title(doc.title)
        clean_tags = [t.strip() for t in doc.tags if t.strip()]
        stored = doc.model_copy(update={"phone": norm_phone, "tags": clean_tags})

        async with self._lock:
            # If caller upserts by matching (phone, norm_title) without explicit doc_id collision,
            # reuse existing doc_id so /admin/vault stays idempotent.
            existing = self._conn.execute(
                "SELECT doc_id FROM vault_docs WHERE doc_id = ? OR (phone = ? AND norm_title = ?)",
                (stored.doc_id, norm_phone, norm_t),
            ).fetchone()
            if existing:
                stored = stored.model_copy(update={"doc_id": existing["doc_id"]})

            self._conn.execute(
                """
                INSERT INTO vault_docs (
                    doc_id, phone, title, norm_title, content, tags_json, status,
                    source_file_id, source_filename, source_mime, ocr_raw_text,
                    suggested_reminders_json, verified_by, verified_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    phone = excluded.phone,
                    title = excluded.title,
                    norm_title = excluded.norm_title,
                    content = excluded.content,
                    tags_json = excluded.tags_json,
                    status = excluded.status,
                    source_file_id = excluded.source_file_id,
                    source_filename = excluded.source_filename,
                    source_mime = excluded.source_mime,
                    ocr_raw_text = excluded.ocr_raw_text,
                    suggested_reminders_json = excluded.suggested_reminders_json,
                    verified_by = excluded.verified_by,
                    verified_at = excluded.verified_at,
                    updated_at = excluded.updated_at
                """,
                (
                    stored.doc_id,
                    stored.phone,
                    stored.title,
                    norm_t,
                    stored.content,
                    json.dumps(stored.tags),
                    stored.status,
                    stored.source_file_id,
                    stored.source_filename,
                    stored.source_mime,
                    stored.ocr_raw_text,
                    json.dumps(stored.suggested_reminders),
                    stored.verified_by,
                    stored.verified_at,
                    stored.updated_at,
                ),
            )
            self._conn.commit()
        await self._maybe_commit()
        return stored

    async def delete_vault_doc(self, phone: str, title: str) -> bool:
        norm_phone = normalize_phone(phone)
        norm_t = normalize_title(title)
        async with self._lock:
            cur = self._conn.execute(
                "DELETE FROM vault_docs WHERE phone = ? AND norm_title = ?",
                (norm_phone, norm_t),
            )
            self._conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            await self._maybe_commit()
        return deleted

    async def delete_vault_doc_by_id(self, doc_id: str) -> bool:
        async with self._lock:
            cur = self._conn.execute("DELETE FROM vault_docs WHERE doc_id = ?", (doc_id,))
            self._conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            await self._maybe_commit()
        return deleted

    async def find_vault_doc(
        self,
        title: str,
        phone: str | None = None,
    ) -> tuple[VaultDocument | None, str | None]:
        # Only verified ground-truth documents are visible to Birbal voice queries.
        docs = await self.list_vault_docs(phone=phone, include_drafts=False)
        matches, _ = _match_docs_for_query(docs, title)
        if not matches:
            return None, "not_found"
        if len(matches) > 1:
            return None, "ambiguous"
        return matches[0], None

    # --- Immutable Upload Files ---
    async def save_upload_file(
        self,
        content: bytes,
        filename: str,
        mime_type: str,
    ) -> str:
        file_id = f"f_{uuid.uuid4().hex[:14]}"
        ext = _safe_ext(filename, mime_type)
        rel_path = f"uploads/{file_id}{ext}"
        abs_path = self._data_dir / rel_path
        abs_path.write_bytes(content)

        async with self._lock:
            self._conn.execute(
                "INSERT INTO files (file_id, rel_path, filename, mime_type, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (file_id, rel_path, filename or f"{file_id}{ext}", mime_type, time.time()),
            )
            self._conn.commit()
        await self._maybe_commit()
        return file_id

    async def read_upload_file(self, file_id: str) -> tuple[bytes, str, str] | None:
        async with self._lock:
            row = self._conn.execute(
                "SELECT rel_path, filename, mime_type FROM files WHERE file_id = ?",
                (file_id,),
            ).fetchone()
        if not row:
            return None
        abs_path = self._data_dir / row["rel_path"]
        if not abs_path.exists():
            return None
        return abs_path.read_bytes(), row["filename"], row["mime_type"]

    # --- Call Sessions ---
    async def bind_call_session(self, session: CallSession) -> None:
        if not session.call_id:
            return
        norm_phone = normalize_phone(session.phone)
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO call_sessions (
                    call_id, phone, preferred_language, last_document_title, created_at_epoch
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(call_id) DO UPDATE SET
                    phone = excluded.phone,
                    preferred_language = excluded.preferred_language
                """,
                (
                    session.call_id,
                    norm_phone,
                    session.preferred_language,
                    session.last_document_title,
                    session.created_at_epoch,
                ),
            )
            cutoff = time.time() - _CALL_SESSION_TTL_SECONDS
            self._conn.execute(
                "DELETE FROM call_sessions WHERE created_at_epoch < ?",
                (cutoff,),
            )
            self._conn.commit()
        await self._maybe_commit()

    async def get_call_session(self, call_id: str) -> CallSession | None:
        if not call_id:
            return None
        async with self._lock:
            row = self._conn.execute(
                "SELECT * FROM call_sessions WHERE call_id = ?",
                (call_id,),
            ).fetchone()
        if not row:
            return None
        session = CallSession(
            call_id=row["call_id"],
            phone=row["phone"],
            preferred_language=row["preferred_language"],
            last_document_title=row["last_document_title"],
            created_at_epoch=float(row["created_at_epoch"]),
        )
        if (time.time() - session.created_at_epoch) > _CALL_SESSION_TTL_SECONDS:
            return None
        return session

    async def update_call_last_doc(self, call_id: str, document_title: str) -> None:
        if not call_id or not document_title:
            return
        async with self._lock:
            self._conn.execute(
                "UPDATE call_sessions SET last_document_title = ? WHERE call_id = ?",
                (document_title, call_id),
            )
            self._conn.commit()
        await self._maybe_commit()

    async def bind_call_phone(self, call_id: str, phone: str) -> None:
        if not call_id or not phone:
            return
        await self.bind_call_session(CallSession(call_id=call_id, phone=phone))

    async def get_call_phone(self, call_id: str) -> str | None:
        session = await self.get_call_session(call_id)
        return session.phone if session and session.phone else None

    # --- Quota ---
    async def get_daily_usage_seconds(self, phone: str, date_ist: str) -> float:
        norm = normalize_phone(phone)
        async with self._lock:
            row = self._conn.execute(
                "SELECT total_seconds FROM daily_quota WHERE phone = ? AND date_ist = ?",
                (norm, date_ist),
            ).fetchone()
        return float(row["total_seconds"]) if row else 0.0

    async def record_call_duration(
        self,
        phone: str,
        date_ist: str,
        call_id: str,
        duration_seconds: float,
    ) -> tuple[bool, float]:
        norm = normalize_phone(phone)
        delta = max(0.0, duration_seconds)
        async with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO quota_dedupe (date_ist, call_id, phone) VALUES (?, ?, ?)",
                (date_ist, call_id, norm),
            )
            if cur.rowcount == 0:
                row = self._conn.execute(
                    "SELECT total_seconds FROM daily_quota WHERE phone = ? AND date_ist = ?",
                    (norm, date_ist),
                ).fetchone()
                return False, float(row["total_seconds"]) if row else 0.0

            self._conn.execute(
                """
                INSERT INTO daily_quota (phone, date_ist, total_seconds)
                VALUES (?, ?, ?)
                ON CONFLICT(phone, date_ist) DO UPDATE SET
                    total_seconds = total_seconds + excluded.total_seconds
                """,
                (norm, date_ist, delta),
            )
            row = self._conn.execute(
                "SELECT total_seconds FROM daily_quota WHERE phone = ? AND date_ist = ?",
                (norm, date_ist),
            ).fetchone()
            self._conn.commit()
            total = float(row["total_seconds"]) if row else delta
        await self._maybe_commit()
        return True, total

    async def reset_daily_usage(self, phone: str, date_ist: str) -> None:
        norm = normalize_phone(phone)
        async with self._lock:
            self._conn.execute(
                "DELETE FROM daily_quota WHERE phone = ? AND date_ist = ?",
                (norm, date_ist),
            )
            self._conn.execute(
                "DELETE FROM quota_dedupe WHERE phone = ? AND date_ist = ?",
                (norm, date_ist),
            )
            self._conn.commit()
        await self._maybe_commit()

    # --- Analytics ---
    async def save_analytics(self, record: CallAnalyticsRecord) -> None:
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO analytics (dedupe_id, payload_json, recorded_at)
                VALUES (?, ?, ?)
                ON CONFLICT(dedupe_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    recorded_at = excluded.recorded_at
                """,
                (record.dedupe_id, record.model_dump_json(), record.recorded_at),
            )
            self._conn.commit()
        await self._maybe_commit()

    async def list_analytics(self, limit: int = 50) -> list[CallAnalyticsRecord]:
        async with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM analytics ORDER BY recorded_at DESC LIMIT ?",
                (max(1, limit),),
            ).fetchall()
        return [CallAnalyticsRecord.model_validate_json(r["payload_json"]) for r in rows]

    async def clear_analytics(self) -> int:
        async with self._lock:
            cur = self._conn.execute("DELETE FROM analytics")
            self._conn.commit()
            deleted = cur.rowcount
        if deleted:
            await self._maybe_commit()
        return deleted

    # --- Web Cache ---
    async def get_cached_web_answer(self, cache_key: str) -> str | None:
        async with self._lock:
            row = self._conn.execute(
                "SELECT answer, expires_at FROM web_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if not row:
                return None
            if time.time() > float(row["expires_at"]):
                self._conn.execute("DELETE FROM web_cache WHERE cache_key = ?", (cache_key,))
                self._conn.commit()
                return None
            return str(row["answer"] or "") or None

    async def set_cached_web_answer(
        self,
        cache_key: str,
        answer: str,
        ttl_seconds: int,
    ) -> None:
        if ttl_seconds <= 0 or not answer:
            return
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO web_cache (cache_key, answer, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    answer = excluded.answer,
                    expires_at = excluded.expires_at
                """,
                (cache_key, answer, time.time() + ttl_seconds),
            )
            self._conn.execute("DELETE FROM web_cache WHERE expires_at < ?", (time.time(),))
            self._conn.commit()
        await self._maybe_commit()

    # --- Reminders & Occurrences ---
    async def upsert_reminder(self, reminder: Reminder) -> Reminder:
        norm = normalize_phone(reminder.phone)
        stored = reminder.model_copy(update={"phone": norm})
        async with self._lock:
            self._conn.execute(
                """
                INSERT INTO reminders (
                    reminder_id, phone, title, message, recurrence, time_ist,
                    days_of_week_json, once_date_ist, end_date_ist, next_run_at_epoch,
                    source_doc_id, created_by, allow_quiet_hours, active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(reminder_id) DO UPDATE SET
                    phone = excluded.phone,
                    title = excluded.title,
                    message = excluded.message,
                    recurrence = excluded.recurrence,
                    time_ist = excluded.time_ist,
                    days_of_week_json = excluded.days_of_week_json,
                    once_date_ist = excluded.once_date_ist,
                    end_date_ist = excluded.end_date_ist,
                    next_run_at_epoch = excluded.next_run_at_epoch,
                    source_doc_id = excluded.source_doc_id,
                    created_by = excluded.created_by,
                    allow_quiet_hours = excluded.allow_quiet_hours,
                    active = excluded.active,
                    updated_at = excluded.updated_at
                """,
                (
                    stored.reminder_id,
                    stored.phone,
                    stored.title,
                    stored.message,
                    stored.recurrence,
                    stored.time_ist,
                    json.dumps(stored.days_of_week),
                    stored.once_date_ist,
                    stored.end_date_ist,
                    stored.next_run_at_epoch,
                    stored.source_doc_id,
                    stored.created_by,
                    int(stored.allow_quiet_hours),
                    int(stored.active),
                    stored.created_at,
                    stored.updated_at,
                ),
            )
            self._conn.commit()
        await self._maybe_commit()
        return stored

    async def get_reminder(self, reminder_id: str) -> Reminder | None:
        async with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reminders WHERE reminder_id = ?",
                (reminder_id,),
            ).fetchone()
        return self._row_to_reminder(row) if row else None

    async def list_reminders(self, phone: str | None = None) -> list[Reminder]:
        async with self._lock:
            if phone:
                rows = self._conn.execute(
                    "SELECT * FROM reminders WHERE phone = ? ORDER BY active DESC, time_ist ASC",
                    (normalize_phone(phone),),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM reminders ORDER BY active DESC, time_ist ASC"
                ).fetchall()
        return [self._row_to_reminder(r) for r in rows]

    async def delete_reminder(self, reminder_id: str) -> bool:
        async with self._lock:
            cur = self._conn.execute(
                "DELETE FROM reminders WHERE reminder_id = ?",
                (reminder_id,),
            )
            self._conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            await self._maybe_commit()
        return deleted

    async def list_due_reminders(self, now_epoch: float) -> list[Reminder]:
        async with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM reminders
                WHERE active = 1 AND next_run_at_epoch IS NOT NULL AND next_run_at_epoch <= ?
                ORDER BY next_run_at_epoch ASC
                """,
                (now_epoch,),
            ).fetchall()
        return [self._row_to_reminder(r) for r in rows]

    async def list_due_retries(self, now_epoch: float) -> list[ReminderOccurrence]:
        async with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM reminder_occurrences
                WHERE status = 'retry_scheduled'
                  AND retry_at_epoch IS NOT NULL
                  AND retry_at_epoch <= ?
                ORDER BY retry_at_epoch ASC
                """,
                (now_epoch,),
            ).fetchall()
        return [self._row_to_occurrence(r) for r in rows]

    async def create_occurrence_if_absent(self, occ: ReminderOccurrence) -> bool:
        async with self._lock:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO reminder_occurrences (
                    occurrence_id, reminder_id, phone, scheduled_for_ist, status,
                    attempt_count, sarvam_attempt_id, interaction_id,
                    retry_at_epoch, outcome_summary, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    occ.occurrence_id,
                    occ.reminder_id,
                    normalize_phone(occ.phone),
                    occ.scheduled_for_ist,
                    occ.status,
                    occ.attempt_count,
                    occ.sarvam_attempt_id,
                    occ.interaction_id,
                    occ.retry_at_epoch,
                    occ.outcome_summary,
                    occ.updated_at,
                ),
            )
            self._conn.commit()
            created = cur.rowcount > 0
        if created:
            await self._maybe_commit()
        return created

    async def update_occurrence(self, occ: ReminderOccurrence) -> None:
        async with self._lock:
            self._conn.execute(
                """
                UPDATE reminder_occurrences SET
                    status = ?,
                    attempt_count = ?,
                    sarvam_attempt_id = ?,
                    interaction_id = ?,
                    retry_at_epoch = ?,
                    outcome_summary = ?,
                    updated_at = ?
                WHERE occurrence_id = ?
                """,
                (
                    occ.status,
                    occ.attempt_count,
                    occ.sarvam_attempt_id,
                    occ.interaction_id,
                    occ.retry_at_epoch,
                    occ.outcome_summary,
                    occ.updated_at,
                    occ.occurrence_id,
                ),
            )
            self._conn.commit()
        await self._maybe_commit()

    async def get_occurrence(self, occurrence_id: str) -> ReminderOccurrence | None:
        async with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reminder_occurrences WHERE occurrence_id = ?",
                (occurrence_id,),
            ).fetchone()
        return self._row_to_occurrence(row) if row else None

    async def get_recent_dialed_occurrence(
        self,
        phone: str,
        max_age_seconds: int = 300,
    ) -> ReminderOccurrence | None:
        norm = normalize_phone(phone)
        async with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM reminder_occurrences
                WHERE phone = ? AND status IN ('dialing', 'dialed')
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (norm,),
            ).fetchone()
        if not row:
            return None
        occ = self._row_to_occurrence(row)
        try:
            updated = datetime.fromisoformat(occ.updated_at.replace("Z", "+00:00"))
        except ValueError:
            return None
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        if (datetime.now(tz=UTC) - updated).total_seconds() <= max_age_seconds:
            return occ
        return None

    async def list_occurrences(
        self,
        phone: str | None = None,
        reminder_id: str | None = None,
        limit: int = 50,
    ) -> list[ReminderOccurrence]:
        clauses: list[str] = []
        params: list[Any] = []
        if phone:
            clauses.append("phone = ?")
            params.append(normalize_phone(phone))
        if reminder_id:
            clauses.append("reminder_id = ?")
            params.append(reminder_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, limit))
        sql = f"SELECT * FROM reminder_occurrences {where} ORDER BY updated_at DESC LIMIT ?"
        async with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_occurrence(r) for r in rows]
