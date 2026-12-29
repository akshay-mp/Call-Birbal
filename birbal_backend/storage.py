from __future__ import annotations

import asyncio
import json
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Protocol

from birbal_backend.models import (
    CallAnalyticsRecord,
    CallSession,
    DailyQuotaRecord,
    Reminder,
    ReminderOccurrence,
    UserProfile,
    VaultDocument,
)
from birbal_backend.phone import normalize_phone

_TITLE_CLEAN_RE = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_RE = re.compile(r"\s+")
_FUZZY_THRESHOLD = 0.80
_STOPWORDS = frozenset(
    {"my", "the", "a", "an", "of", "from", "for", "about", "paper", "doc", "document", "file"}
)
_CALL_SESSION_TTL_SECONDS = 24 * 3600
_MAX_CALL_SESSIONS = 500
_MAX_ANALYTICS_IDS = 200
_MAX_WEB_CACHE_KEYS = 200


def normalize_title(title: str) -> str:
    lowered = title.strip().lower()
    cleaned = _TITLE_CLEAN_RE.sub(" ", lowered)
    return _MULTISPACE_RE.sub(" ", cleaned).strip()


def _meaningful_tokens(text: str) -> set[str]:
    return {t for t in normalize_title(text).split() if len(t) >= 2 and t not in _STOPWORDS}


def _match_docs_for_query(
    docs: list[VaultDocument],
    query_title: str,
) -> tuple[list[VaultDocument], str]:
    """Return matching documents and tier ('exact', 'normalized', 'tag', 'fuzzy', or 'none')."""
    if not docs or not query_title.strip():
        return [], "none"

    q_lower = query_title.strip().lower()
    exact = [d for d in docs if d.title.strip().lower() == q_lower]
    if exact:
        return exact, "exact"

    q_norm = normalize_title(query_title)
    if not q_norm:
        return [], "none"
    normalized = [d for d in docs if normalize_title(d.title) == q_norm]
    if normalized:
        return normalized, "normalized"

    # Priority 3: exact tag match or strong fuzzy/substring title or tag-token overlap
    q_tokens = _meaningful_tokens(query_title)
    scored: list[tuple[float, str, VaultDocument]] = []
    for doc in docs:
        d_norm = normalize_title(doc.title)
        norm_tags = [normalize_title(t) for t in doc.tags if normalize_title(t)]

        # Direct tag hit
        if q_norm in norm_tags:
            scored.append((0.95, "tag", doc))
            continue

        # Substring title match
        if d_norm and (q_norm in d_norm or d_norm in q_norm):
            overlap = min(len(q_norm), len(d_norm)) / max(len(q_norm), len(d_norm))
            scored.append((max(0.86, overlap), "fuzzy", doc))
            continue

        # Token overlap across title + tags (helps ASR phrases like "BP medicine")
        best_score = 0.0
        tier = "fuzzy"
        if d_norm:
            ratio = SequenceMatcher(None, q_norm, d_norm).ratio()
            if ratio >= _FUZZY_THRESHOLD:
                best_score = ratio

        if q_tokens and norm_tags:
            tag_tokens: set[str] = set()
            for tag in norm_tags:
                tag_tokens.update(_meaningful_tokens(tag))
            title_tokens = _meaningful_tokens(doc.title)
            combined_tokens = tag_tokens | title_tokens
            if combined_tokens:
                hits = q_tokens & combined_tokens
                tag_hits = q_tokens & tag_tokens
                if tag_hits:
                    token_score = len(hits) / len(q_tokens)
                    if token_score >= 0.5:
                        candidate = 0.80 + 0.14 * token_score
                        if candidate > best_score:
                            best_score = candidate
                            tier = "tag"

        if best_score >= _FUZZY_THRESHOLD:
            scored.append((best_score, tier, doc))

    if not scored:
        return [], "none"

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score = scored[0][0]
    best_tier = scored[0][1]
    top_matches = [doc for score, _tier, doc in scored if abs(score - best_score) < 0.05]
    return top_matches, best_tier


def _match_catalog_entries(
    catalog: dict[str, list[dict[str, Any]]],
    query_title: str,
) -> list[tuple[str, str]]:
    """Match query against compact vault catalog -> list of (phone, title)."""
    pseudo_docs: list[VaultDocument] = []
    for phone, entries in catalog.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict) and entry.get("title"):
                pseudo_docs.append(
                    VaultDocument(
                        phone=phone,
                        title=str(entry["title"]),
                        content="",
                        tags=[str(t) for t in entry.get("tags") or []],
                    )
                )
    matches, _ = _match_docs_for_query(pseudo_docs, query_title)
    return [(d.phone, d.title) for d in matches]


class Store(Protocol):
    async def get_user(self, phone: str) -> UserProfile | None: ...
    async def list_users(self) -> list[UserProfile]: ...
    async def upsert_user(self, user: UserProfile) -> UserProfile: ...
    async def delete_user(self, phone: str) -> bool: ...
    async def list_vault_docs(
        self,
        phone: str | None = None,
        include_drafts: bool = False,
    ) -> list[VaultDocument]: ...
    async def get_vault_doc_by_id(self, doc_id: str) -> VaultDocument | None: ...
    async def upsert_vault_doc(self, doc: VaultDocument) -> VaultDocument: ...
    async def delete_vault_doc(self, phone: str, title: str) -> bool: ...
    async def delete_vault_doc_by_id(self, doc_id: str) -> bool: ...
    async def save_upload_file(self, content: bytes, filename: str, mime_type: str) -> str: ...
    async def read_upload_file(self, file_id: str) -> tuple[bytes, str, str] | None: ...
    async def upsert_reminder(self, reminder: Reminder) -> Reminder: ...
    async def get_reminder(self, reminder_id: str) -> Reminder | None: ...
    async def list_reminders(self, phone: str | None = None) -> list[Reminder]: ...
    async def delete_reminder(self, reminder_id: str) -> bool: ...
    async def list_due_reminders(self, now_epoch: float) -> list[Reminder]: ...
    async def list_due_retries(self, now_epoch: float) -> list[ReminderOccurrence]: ...
    async def create_occurrence_if_absent(self, occ: ReminderOccurrence) -> bool: ...
    async def update_occurrence(self, occ: ReminderOccurrence) -> None: ...
    async def get_occurrence(self, occurrence_id: str) -> ReminderOccurrence | None: ...
    async def list_occurrences(
        self,
        phone: str | None = None,
        reminder_id: str | None = None,
        limit: int = 50,
    ) -> list[ReminderOccurrence]: ...
    async def find_vault_doc(
        self,
        title: str,
        phone: str | None = None,
    ) -> tuple[VaultDocument | None, str | None]: ...
    async def bind_call_session(self, session: CallSession) -> None: ...
    async def get_call_session(self, call_id: str) -> CallSession | None: ...
    async def update_call_last_doc(self, call_id: str, document_title: str) -> None: ...
    async def bind_call_phone(self, call_id: str, phone: str) -> None: ...
    async def get_call_phone(self, call_id: str) -> str | None: ...
    async def get_daily_usage_seconds(self, phone: str, date_ist: str) -> float: ...
    async def record_call_duration(
        self,
        phone: str,
        date_ist: str,
        call_id: str,
        duration_seconds: float,
    ) -> tuple[bool, float]: ...
    async def reset_daily_usage(self, phone: str, date_ist: str) -> None: ...
    async def save_analytics(self, record: CallAnalyticsRecord) -> None: ...
    async def list_analytics(self, limit: int = 50) -> list[CallAnalyticsRecord]: ...
    async def get_cached_web_answer(self, cache_key: str) -> str | None: ...
    async def set_cached_web_answer(
        self,
        cache_key: str,
        answer: str,
        ttl_seconds: int,
    ) -> None: ...


class InMemoryStore:
    """Async in-memory Store implementation for unit tests."""

    def __init__(self) -> None:
        self._users: dict[str, dict[str, Any]] = {}
        self._vault: dict[str, dict[str, dict[str, Any]]] = {}
        self._quota: dict[str, dict[str, Any]] = {}
        self._quota_dedupe: set[str] = set()
        self._analytics: dict[str, dict[str, Any]] = {}
        self._recent_analytics_ids: list[str] = []
        self._call_sessions: dict[str, dict[str, Any]] = {}
        self._recent_call_ids: list[str] = []
        self._web_cache: dict[str, dict[str, Any]] = {}
        self._recent_wcache_keys: list[str] = []
        self._files: dict[str, tuple[bytes, str, str]] = {}
        self._reminders: dict[str, dict[str, Any]] = {}
        self._occurrences: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def get_user(self, phone: str) -> UserProfile | None:
        norm = normalize_phone(phone)
        raw = self._users.get(norm)
        return UserProfile.model_validate(raw) if raw else None

    async def list_users(self) -> list[UserProfile]:
        users = [UserProfile.model_validate(r) for r in self._users.values()]
        users.sort(key=lambda u: (u.caller_name.lower(), u.phone))
        return users

    async def upsert_user(self, user: UserProfile) -> UserProfile:
        norm = normalize_phone(user.phone)
        stored = user.model_copy(update={"phone": norm})
        async with self._lock:
            self._users[norm] = stored.model_dump()
        return stored

    async def delete_user(self, phone: str) -> bool:
        norm = normalize_phone(phone)
        async with self._lock:
            return self._users.pop(norm, None) is not None

    async def list_vault_docs(
        self,
        phone: str | None = None,
        include_drafts: bool = False,
    ) -> list[VaultDocument]:
        docs: list[VaultDocument] = []
        if phone:
            caller_docs = self._vault.get(normalize_phone(phone), {})
            docs = [VaultDocument.model_validate(d) for d in caller_docs.values()]
        else:
            for caller_docs in self._vault.values():
                docs.extend(VaultDocument.model_validate(d) for d in caller_docs.values())
        if not include_drafts:
            docs = [d for d in docs if d.status == "verified"]
        docs.sort(key=lambda d: d.title.lower())
        return docs

    async def get_vault_doc_by_id(self, doc_id: str) -> VaultDocument | None:
        for caller_docs in self._vault.values():
            for raw in caller_docs.values():
                if raw.get("doc_id") == doc_id:
                    return VaultDocument.model_validate(raw)
        return None

    async def delete_vault_doc_by_id(self, doc_id: str) -> bool:
        async with self._lock:
            for caller_docs in self._vault.values():
                for key, raw in list(caller_docs.items()):
                    if raw.get("doc_id") == doc_id:
                        del caller_docs[key]
                        return True
        return False

    async def save_upload_file(self, content: bytes, filename: str, mime_type: str) -> str:
        import uuid

        fid = f"f_{uuid.uuid4().hex[:14]}"
        self._files[fid] = (content, filename, mime_type)
        return fid

    async def read_upload_file(self, file_id: str) -> tuple[bytes, str, str] | None:
        return self._files.get(file_id)

    async def upsert_reminder(self, reminder: Reminder) -> Reminder:
        stored = reminder.model_copy(update={"phone": normalize_phone(reminder.phone)})
        self._reminders[stored.reminder_id] = stored.model_dump()
        return stored

    async def get_reminder(self, reminder_id: str) -> Reminder | None:
        raw = self._reminders.get(reminder_id)
        return Reminder.model_validate(raw) if raw else None

    async def list_reminders(self, phone: str | None = None) -> list[Reminder]:
        rems = [Reminder.model_validate(r) for r in self._reminders.values()]
        if phone:
            norm = normalize_phone(phone)
            rems = [r for r in rems if r.phone == norm]
        rems.sort(key=lambda r: (not r.active, r.time_ist))
        return rems

    async def delete_reminder(self, reminder_id: str) -> bool:
        return self._reminders.pop(reminder_id, None) is not None

    async def list_due_reminders(self, now_epoch: float) -> list[Reminder]:
        rems = [
            Reminder.model_validate(r)
            for r in self._reminders.values()
            if r.get("active")
            and r.get("next_run_at_epoch") is not None
            and float(r["next_run_at_epoch"]) <= now_epoch
        ]
        rems.sort(key=lambda r: r.next_run_at_epoch or 0.0)
        return rems

    async def list_due_retries(self, now_epoch: float) -> list[ReminderOccurrence]:
        return [
            ReminderOccurrence.model_validate(o)
            for o in self._occurrences.values()
            if o.get("status") == "retry_scheduled"
            and o.get("retry_at_epoch") is not None
            and float(o["retry_at_epoch"]) <= now_epoch
        ]

    async def create_occurrence_if_absent(self, occ: ReminderOccurrence) -> bool:
        if occ.occurrence_id in self._occurrences:
            return False
        self._occurrences[occ.occurrence_id] = occ.model_dump()
        return True

    async def update_occurrence(self, occ: ReminderOccurrence) -> None:
        self._occurrences[occ.occurrence_id] = occ.model_dump()

    async def get_occurrence(self, occurrence_id: str) -> ReminderOccurrence | None:
        raw = self._occurrences.get(occurrence_id)
        return ReminderOccurrence.model_validate(raw) if raw else None

    async def list_occurrences(
        self,
        phone: str | None = None,
        reminder_id: str | None = None,
        limit: int = 50,
    ) -> list[ReminderOccurrence]:
        occs = [ReminderOccurrence.model_validate(o) for o in self._occurrences.values()]
        if phone:
            norm = normalize_phone(phone)
            occs = [o for o in occs if o.phone == norm]
        if reminder_id:
            occs = [o for o in occs if o.reminder_id == reminder_id]
        occs.sort(key=lambda o: o.updated_at, reverse=True)
        return occs[: max(1, limit)]

    async def upsert_vault_doc(self, doc: VaultDocument) -> VaultDocument:
        norm_phone = normalize_phone(doc.phone)
        norm_t = normalize_title(doc.title)
        clean_tags = [t.strip() for t in doc.tags if t.strip()]
        stored = doc.model_copy(update={"phone": norm_phone, "tags": clean_tags})
        async with self._lock:
            caller_docs = self._vault.setdefault(norm_phone, {})
            caller_docs[norm_t] = stored.model_dump()
        return stored

    async def delete_vault_doc(self, phone: str, title: str) -> bool:
        norm_phone = normalize_phone(phone)
        norm_t = normalize_title(title)
        async with self._lock:
            caller_docs = self._vault.get(norm_phone)
            if not caller_docs or norm_t not in caller_docs:
                return False
            del caller_docs[norm_t]
            return True

    async def find_vault_doc(
        self,
        title: str,
        phone: str | None = None,
    ) -> tuple[VaultDocument | None, str | None]:
        norm_phone = normalize_phone(phone) if phone else ""
        if norm_phone:
            docs = await self.list_vault_docs(norm_phone)
            matches, _ = _match_docs_for_query(docs, title)
            if not matches:
                return None, "not_found"
            if len(matches) > 1:
                return None, "ambiguous"
            return matches[0], None

        all_docs: list[VaultDocument] = []
        for caller_docs in self._vault.values():
            all_docs.extend(VaultDocument.model_validate(d) for d in caller_docs.values())
        matches, _ = _match_docs_for_query(all_docs, title)
        if not matches:
            return None, "not_found"
        if len(matches) > 1:
            return None, "ambiguous"
        return matches[0], None

    async def bind_call_session(self, session: CallSession) -> None:
        if not session.call_id:
            return
        norm_phone = normalize_phone(session.phone)
        stored = session.model_copy(update={"phone": norm_phone})
        async with self._lock:
            self._call_sessions[session.call_id] = stored.model_dump()
            if session.call_id in self._recent_call_ids:
                self._recent_call_ids.remove(session.call_id)
            self._recent_call_ids.append(session.call_id)
            while len(self._recent_call_ids) > _MAX_CALL_SESSIONS:
                evicted = self._recent_call_ids.pop(0)
                self._call_sessions.pop(evicted, None)

    async def get_call_session(self, call_id: str) -> CallSession | None:
        if not call_id:
            return None
        raw = self._call_sessions.get(call_id)
        if not raw:
            return None
        session = CallSession.model_validate(raw)
        if (time.time() - session.created_at_epoch) > _CALL_SESSION_TTL_SECONDS:
            async with self._lock:
                self._call_sessions.pop(call_id, None)
                if call_id in self._recent_call_ids:
                    self._recent_call_ids.remove(call_id)
            return None
        return session

    async def update_call_last_doc(self, call_id: str, document_title: str) -> None:
        if not call_id or not document_title:
            return
        async with self._lock:
            raw = self._call_sessions.get(call_id)
            if not raw:
                return
            raw["last_document_title"] = document_title
            self._call_sessions[call_id] = raw

    async def bind_call_phone(self, call_id: str, phone: str) -> None:
        if not call_id or not phone:
            return
        await self.bind_call_session(CallSession(call_id=call_id, phone=phone))

    async def get_call_phone(self, call_id: str) -> str | None:
        session = await self.get_call_session(call_id)
        return session.phone if session and session.phone else None

    async def get_daily_usage_seconds(self, phone: str, date_ist: str) -> float:
        key = f"{normalize_phone(phone)}:{date_ist}"
        raw = self._quota.get(key)
        if not raw:
            return 0.0
        return float(raw.get("total_seconds", 0.0))

    async def record_call_duration(
        self,
        phone: str,
        date_ist: str,
        call_id: str,
        duration_seconds: float,
    ) -> tuple[bool, float]:
        norm = normalize_phone(phone)
        key = f"{norm}:{date_ist}"
        async with self._lock:
            raw = self._quota.get(key)
            record = (
                DailyQuotaRecord.model_validate(raw)
                if raw
                else DailyQuotaRecord(phone=norm, date_ist=date_ist)
            )
            dedupe_key = f"{date_ist}:{call_id}"
            if dedupe_key in self._quota_dedupe or call_id in record.processed_call_ids:
                return False, record.total_seconds
            self._quota_dedupe.add(dedupe_key)
            record.processed_call_ids.append(call_id)
            record.total_seconds += max(0.0, duration_seconds)
            self._quota[key] = record.model_dump()
            return True, record.total_seconds

    async def reset_daily_usage(self, phone: str, date_ist: str) -> None:
        key = f"{normalize_phone(phone)}:{date_ist}"
        async with self._lock:
            raw = self._quota.pop(key, None)
            if isinstance(raw, dict):
                for cid in raw.get("processed_call_ids") or []:
                    self._quota_dedupe.discard(f"{date_ist}:{cid}")

    async def save_analytics(self, record: CallAnalyticsRecord) -> None:
        async with self._lock:
            self._analytics[record.dedupe_id] = record.model_dump()
            if record.dedupe_id in self._recent_analytics_ids:
                self._recent_analytics_ids.remove(record.dedupe_id)
            self._recent_analytics_ids.insert(0, record.dedupe_id)
            self._recent_analytics_ids = self._recent_analytics_ids[:_MAX_ANALYTICS_IDS]

    async def list_analytics(self, limit: int = 50) -> list[CallAnalyticsRecord]:
        ids = self._recent_analytics_ids[: max(1, limit)]
        records = [
            CallAnalyticsRecord.model_validate(self._analytics[i])
            for i in ids
            if i in self._analytics
        ]
        records.sort(key=lambda r: r.recorded_at, reverse=True)
        return records

    async def get_cached_web_answer(self, cache_key: str) -> str | None:
        entry = self._web_cache.get(cache_key)
        if not entry:
            return None
        if time.time() > float(entry.get("expires_at", 0.0)):
            async with self._lock:
                self._web_cache.pop(cache_key, None)
            return None
        return str(entry.get("answer") or "") or None

    async def set_cached_web_answer(
        self,
        cache_key: str,
        answer: str,
        ttl_seconds: int,
    ) -> None:
        if ttl_seconds <= 0 or not answer:
            return
        async with self._lock:
            self._web_cache[cache_key] = {
                "answer": answer,
                "expires_at": time.time() + ttl_seconds,
            }
            if cache_key in self._recent_wcache_keys:
                self._recent_wcache_keys.remove(cache_key)
            self._recent_wcache_keys.append(cache_key)
            while len(self._recent_wcache_keys) > _MAX_WEB_CACHE_KEYS:
                evicted = self._recent_wcache_keys.pop(0)
                self._web_cache.pop(evicted, None)


class LocalJsonStore(InMemoryStore):
    """InMemoryStore persisted to a JSON file for local uvicorn development."""

    def __init__(self, path: str = "local_store.json") -> None:
        super().__init__()
        self._path = Path(path)
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(data, dict):
            self._users = data.get("users", {})
            self._vault = data.get("vault", {})
            self._quota = data.get("quota", {})
            self._quota_dedupe = set(data.get("quota_dedupe", []))
            self._analytics = data.get("analytics", {})
            self._recent_analytics_ids = data.get("recent_analytics_ids", [])
            self._call_sessions = data.get("call_sessions", {})
            self._recent_call_ids = data.get("recent_call_ids", [])

    def _save(self) -> None:
        payload = {
            "users": self._users,
            "vault": self._vault,
            "quota": self._quota,
            "quota_dedupe": sorted(self._quota_dedupe),
            "analytics": self._analytics,
            "recent_analytics_ids": self._recent_analytics_ids,
            "call_sessions": self._call_sessions,
            "recent_call_ids": self._recent_call_ids,
        }
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self._path)

    async def upsert_user(self, user: UserProfile) -> UserProfile:
        res = await super().upsert_user(user)
        self._save()
        return res

    async def upsert_vault_doc(self, doc: VaultDocument) -> VaultDocument:
        res = await super().upsert_vault_doc(doc)
        self._save()
        return res

    async def delete_vault_doc(self, phone: str, title: str) -> bool:
        deleted = await super().delete_vault_doc(phone, title)
        if deleted:
            self._save()
        return deleted

    async def bind_call_session(self, session: CallSession) -> None:
        await super().bind_call_session(session)
        self._save()

    async def update_call_last_doc(self, call_id: str, document_title: str) -> None:
        await super().update_call_last_doc(call_id, document_title)
        self._save()

    async def record_call_duration(
        self,
        phone: str,
        date_ist: str,
        call_id: str,
        duration_seconds: float,
    ) -> tuple[bool, float]:
        added, total = await super().record_call_duration(
            phone, date_ist, call_id, duration_seconds
        )
        if added:
            self._save()
        return added, total

    async def reset_daily_usage(self, phone: str, date_ist: str) -> None:
        await super().reset_daily_usage(phone, date_ist)
        self._save()

    async def save_analytics(self, record: CallAnalyticsRecord) -> None:
        await super().save_analytics(record)
        self._save()


class ModalDictStore:
    """Async Store backed by 4 persistent Modal Dicts using indexed .aio access (no key scans)."""

    def __init__(self, namespace: str = "birbal") -> None:
        import modal

        self._users = modal.Dict.from_name(f"{namespace}-users", create_if_missing=True)
        self._vault = modal.Dict.from_name(f"{namespace}-vault", create_if_missing=True)
        self._quota = modal.Dict.from_name(f"{namespace}-quota", create_if_missing=True)
        self._analytics = modal.Dict.from_name(f"{namespace}-analytics", create_if_missing=True)
        self._lock = asyncio.Lock()

    async def get_user(self, phone: str) -> UserProfile | None:
        norm = normalize_phone(phone)
        raw = await self._users.get.aio(norm)
        return UserProfile.model_validate(raw) if raw else None

    async def upsert_user(self, user: UserProfile) -> UserProfile:
        norm = normalize_phone(user.phone)
        stored = user.model_copy(update={"phone": norm})
        await self._users.put.aio(norm, stored.model_dump())
        return stored

    async def list_vault_docs(self, phone: str) -> list[VaultDocument]:
        norm = normalize_phone(phone)
        caller_docs = await self._vault.get.aio(f"caller:{norm}")
        if not isinstance(caller_docs, dict):
            return []
        docs = [VaultDocument.model_validate(d) for d in caller_docs.values()]
        docs.sort(key=lambda d: d.title.lower())
        return docs

    async def upsert_vault_doc(self, doc: VaultDocument) -> VaultDocument:
        norm_phone = normalize_phone(doc.phone)
        norm_t = normalize_title(doc.title)
        clean_tags = [t.strip() for t in doc.tags if t.strip()]
        stored = doc.model_copy(update={"phone": norm_phone, "tags": clean_tags})
        caller_key = f"caller:{norm_phone}"
        index_key = f"title_index:{norm_t}"

        async with self._lock:
            caller_docs = await self._vault.get.aio(caller_key)
            if not isinstance(caller_docs, dict):
                caller_docs = {}
            caller_docs[norm_t] = stored.model_dump()
            await self._vault.put.aio(caller_key, caller_docs)

            owners = await self._vault.get.aio(index_key)
            if not isinstance(owners, list):
                owners = []
            if norm_phone not in owners:
                owners.append(norm_phone)
                await self._vault.put.aio(index_key, owners)

            # Keep compact catalog index so fuzzy/tag lookup avoids O(N) keys.aio() scan.
            catalog = await self._vault.get.aio("vault_catalog")
            if not isinstance(catalog, dict):
                catalog = {}
            catalog[norm_phone] = [
                {
                    "title": str(d.get("title") or ""),
                    "tags": list(d.get("tags") or []),
                }
                for d in caller_docs.values()
                if isinstance(d, dict) and d.get("title")
            ]
            await self._vault.put.aio("vault_catalog", catalog)
        return stored

    async def delete_vault_doc(self, phone: str, title: str) -> bool:
        norm_phone = normalize_phone(phone)
        norm_t = normalize_title(title)
        caller_key = f"caller:{norm_phone}"
        index_key = f"title_index:{norm_t}"

        async with self._lock:
            caller_docs = await self._vault.get.aio(caller_key)
            if not isinstance(caller_docs, dict) or norm_t not in caller_docs:
                return False
            del caller_docs[norm_t]
            await self._vault.put.aio(caller_key, caller_docs)

            owners = await self._vault.get.aio(index_key)
            if isinstance(owners, list) and norm_phone in owners:
                owners = [p for p in owners if p != norm_phone]
                if owners:
                    await self._vault.put.aio(index_key, owners)
                else:
                    await self._vault.pop.aio(index_key, None)

            catalog = await self._vault.get.aio("vault_catalog")
            if isinstance(catalog, dict):
                if caller_docs:
                    catalog[norm_phone] = [
                        {
                            "title": str(d.get("title") or ""),
                            "tags": list(d.get("tags") or []),
                        }
                        for d in caller_docs.values()
                        if isinstance(d, dict) and d.get("title")
                    ]
                else:
                    catalog.pop(norm_phone, None)
                await self._vault.put.aio("vault_catalog", catalog)
            return True

    async def find_vault_doc(
        self,
        title: str,
        phone: str | None = None,
    ) -> tuple[VaultDocument | None, str | None]:
        norm_phone = normalize_phone(phone) if phone else ""
        if norm_phone:
            docs = await self.list_vault_docs(norm_phone)
            matches, _ = _match_docs_for_query(docs, title)
            if not matches:
                return None, "not_found"
            if len(matches) > 1:
                return None, "ambiguous"
            return matches[0], None

        # O(1) exact/normalized global title index check first
        norm_t = normalize_title(title)
        if norm_t:
            owners = await self._vault.get.aio(f"title_index:{norm_t}")
            if isinstance(owners, list) and owners:
                if len(owners) > 1:
                    return None, "ambiguous"
                docs = await self.list_vault_docs(owners[0])
                matches, _ = _match_docs_for_query(docs, title)
                if len(matches) == 1:
                    return matches[0], None
                if len(matches) > 1:
                    return None, "ambiguous"

        # Single-RPC fuzzy/tag fallback via compact vault_catalog index
        catalog = await self._vault.get.aio("vault_catalog")
        if isinstance(catalog, dict) and catalog:
            hits = _match_catalog_entries(catalog, title)
            if not hits:
                return None, "not_found"
            if len(hits) > 1:
                return None, "ambiguous"
            hit_phone, hit_title = hits[0]
            docs = await self.list_vault_docs(hit_phone)
            matches, _ = _match_docs_for_query(docs, hit_title)
            if len(matches) == 1:
                return matches[0], None
            if len(matches) > 1:
                return None, "ambiguous"

        return None, "not_found"

    async def bind_call_session(self, session: CallSession) -> None:
        if not session.call_id:
            return
        stored = session.model_copy(update={"phone": normalize_phone(session.phone)})
        await self._analytics.put.aio(f"session:{session.call_id}", stored.model_dump())

        async with self._lock:
            recent = await self._analytics.get.aio("recent_call_ids")
            if not isinstance(recent, list):
                recent = []
            if session.call_id in recent:
                recent.remove(session.call_id)
            recent.append(session.call_id)
            to_evict: list[str] = []
            while len(recent) > _MAX_CALL_SESSIONS:
                to_evict.append(recent.pop(0))
            await self._analytics.put.aio("recent_call_ids", recent)

        for evicted_id in to_evict:
            await self._analytics.pop.aio(f"session:{evicted_id}", None)

    async def get_call_session(self, call_id: str) -> CallSession | None:
        if not call_id:
            return None
        raw = await self._analytics.get.aio(f"session:{call_id}")
        if not isinstance(raw, dict):
            return None
        session = CallSession.model_validate(raw)
        if (time.time() - session.created_at_epoch) > _CALL_SESSION_TTL_SECONDS:
            await self._analytics.pop.aio(f"session:{call_id}", None)
            return None
        return session

    async def update_call_last_doc(self, call_id: str, document_title: str) -> None:
        if not call_id or not document_title:
            return
        async with self._lock:
            raw = await self._analytics.get.aio(f"session:{call_id}")
            if not isinstance(raw, dict):
                return
            raw["last_document_title"] = document_title
            await self._analytics.put.aio(f"session:{call_id}", raw)

    async def bind_call_phone(self, call_id: str, phone: str) -> None:
        if not call_id or not phone:
            return
        await self.bind_call_session(CallSession(call_id=call_id, phone=phone))

    async def get_call_phone(self, call_id: str) -> str | None:
        session = await self.get_call_session(call_id)
        return session.phone if session and session.phone else None

    async def get_daily_usage_seconds(self, phone: str, date_ist: str) -> float:
        key = f"{normalize_phone(phone)}:{date_ist}"
        raw = await self._quota.get.aio(key)
        if not isinstance(raw, dict):
            return 0.0
        return float(raw.get("total_seconds", 0.0))

    async def record_call_duration(
        self,
        phone: str,
        date_ist: str,
        call_id: str,
        duration_seconds: float,
    ) -> tuple[bool, float]:
        norm = normalize_phone(phone)
        key = f"{norm}:{date_ist}"
        dedupe_key = f"dedupe:{date_ist}:{call_id}"
        async with self._lock:
            already = await self._quota.get.aio(dedupe_key)
            raw = await self._quota.get.aio(key)
            record = (
                DailyQuotaRecord.model_validate(raw)
                if isinstance(raw, dict)
                else DailyQuotaRecord(phone=norm, date_ist=date_ist)
            )
            if already or call_id in record.processed_call_ids:
                return False, record.total_seconds
            await self._quota.put.aio(dedupe_key, True)
            record.processed_call_ids.append(call_id)
            record.total_seconds += max(0.0, duration_seconds)
            await self._quota.put.aio(key, record.model_dump())
            return True, record.total_seconds

    async def reset_daily_usage(self, phone: str, date_ist: str) -> None:
        key = f"{normalize_phone(phone)}:{date_ist}"
        async with self._lock:
            raw = await self._quota.pop.aio(key, None)
            if isinstance(raw, dict):
                for cid in raw.get("processed_call_ids") or []:
                    await self._quota.pop.aio(f"dedupe:{date_ist}:{cid}", None)

    async def save_analytics(self, record: CallAnalyticsRecord) -> None:
        await self._analytics.put.aio(f"rec:{record.dedupe_id}", record.model_dump())
        async with self._lock:
            recent = await self._analytics.get.aio("recent_analytics_ids")
            if not isinstance(recent, list):
                recent = []
            if record.dedupe_id in recent:
                recent.remove(record.dedupe_id)
            recent.insert(0, record.dedupe_id)
            await self._analytics.put.aio(
                "recent_analytics_ids",
                recent[:_MAX_ANALYTICS_IDS],
            )

    async def list_analytics(self, limit: int = 50) -> list[CallAnalyticsRecord]:
        recent = await self._analytics.get.aio("recent_analytics_ids")
        if not isinstance(recent, list) or not recent:
            return []
        ids = [str(i) for i in recent[: max(1, limit)]]
        raws = await asyncio.gather(
            *(self._analytics.get.aio(f"rec:{dedupe_id}") for dedupe_id in ids),
            return_exceptions=True,
        )
        records = [
            CallAnalyticsRecord.model_validate(raw)
            for raw in raws
            if isinstance(raw, dict)
        ]
        records.sort(key=lambda r: r.recorded_at, reverse=True)
        return records

    async def get_cached_web_answer(self, cache_key: str) -> str | None:
        raw = await self._analytics.get.aio(f"wcache:{cache_key}")
        if not isinstance(raw, dict):
            return None
        if time.time() > float(raw.get("expires_at", 0.0)):
            await self._analytics.pop.aio(f"wcache:{cache_key}", None)
            return None
        return str(raw.get("answer") or "") or None

    async def set_cached_web_answer(
        self,
        cache_key: str,
        answer: str,
        ttl_seconds: int,
    ) -> None:
        if ttl_seconds <= 0 or not answer:
            return
        await self._analytics.put.aio(
            f"wcache:{cache_key}",
            {"answer": answer, "expires_at": time.time() + ttl_seconds},
        )
        async with self._lock:
            keys = await self._analytics.get.aio("recent_wcache_keys")
            if not isinstance(keys, list):
                keys = []
            if cache_key in keys:
                keys.remove(cache_key)
            keys.append(cache_key)
            evicted: list[str] = []
            while len(keys) > _MAX_WEB_CACHE_KEYS:
                evicted.append(keys.pop(0))
            await self._analytics.put.aio("recent_wcache_keys", keys)
        for old_key in evicted:
            await self._analytics.pop.aio(f"wcache:{old_key}", None)
