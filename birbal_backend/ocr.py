from __future__ import annotations

import asyncio
import io
import json
import time
import zipfile
from typing import Any

import httpx

from birbal_backend.config import Settings
from birbal_backend.llm import LLMError
from birbal_backend.services import LLMProtocol

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_MIMES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "text/plain",
    "text/markdown",
}


class OCRError(Exception):
    """Raised when document OCR extraction fails or yields no readable text."""


def _collect_text_from_json(obj: Any, out: list[str]) -> None:
    if isinstance(obj, str):
        stripped = obj.strip()
        if stripped:
            out.append(stripped)
        return
    if isinstance(obj, dict):
        for key in ("markdown", "md", "text", "content"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                out.append(val.strip())
                return
        for key in ("pages", "blocks", "results", "data", "items"):
            if key in obj:
                _collect_text_from_json(obj[key], out)
        return
    if isinstance(obj, list):
        for item in obj:
            _collect_text_from_json(item, out)


def _extract_text_from_zip(zip_bytes: bytes) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = sorted(zf.namelist())
        md_names = [n for n in names if n.lower().endswith((".md", ".txt"))]
        target_names = md_names or [n for n in names if n.lower().endswith(".json")]
        for name in target_names:
            raw = zf.read(name).decode("utf-8", errors="replace").strip()
            if not raw:
                continue
            if name.lower().endswith(".json"):
                try:
                    parsed = json.loads(raw)
                    _collect_text_from_json(parsed, parts)
                    continue
                except json.JSONDecodeError:
                    pass
            parts.append(raw)
    return "\n\n".join(parts).strip()


class SarvamDocumentAIClient:
    """Async client for Sarvam Document Intelligence (Sarvam Vision) parse jobs."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http_client
        self._settings = settings

    async def extract_text(
        self,
        file_bytes: bytes,
        filename: str,
        mime_type: str,
        language: str = "en-IN",
    ) -> str:
        clean_mime = (mime_type or "").split(";")[0].strip().lower()
        lower_name = (filename or "").lower()

        if not file_bytes:
            raise OCRError("Uploaded file is empty.")
        if len(file_bytes) > MAX_UPLOAD_BYTES:
            raise OCRError("File exceeds 10 MB limit.")

        # Direct decode for plain text / markdown uploads
        if clean_mime.startswith("text/") or lower_name.endswith((".txt", ".md")):
            text = file_bytes.decode("utf-8", errors="replace").strip()
            if not text:
                raise OCRError("Text file contains no readable text.")
            return text

        if clean_mime not in ALLOWED_MIMES:
            raise OCRError(f"Unsupported file type: {clean_mime or 'unknown'}")

        api_key = self._settings.sarvam_api_key.strip()
        if not api_key:
            raise OCRError("SARVAM_API_KEY is not configured.")

        base_url = self._settings.sarvam_doc_ai_base_url.rstrip("/")
        headers = {"api-subscription-key": api_key}

        try:
            submit_resp = await self._http.post(
                f"{base_url}/doc-ai/v1/job/parse",
                headers=headers,
                files={"file": (filename or "document", file_bytes, clean_mime)},
                data={
                    "language": language or "en-IN",
                    "output_format": "md",
                    "content_type": "mixed",
                },
                timeout=20.0,
            )
            submit_resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise OCRError(f"OCR submission failed: {type(exc).__name__}") from exc

        submit_body = submit_resp.json()
        job_id = str(submit_body.get("job_id") or "").strip()
        if not job_id:
            raise OCRError("OCR API did not return a job_id.")

        deadline = time.monotonic() + max(5.0, self._settings.ocr_poll_timeout_seconds)
        terminal = {"completed", "partially_completed", "failed", "rejected"}
        job_state = ""

        while time.monotonic() < deadline:
            await asyncio.sleep(1.5)
            try:
                st_resp = await self._http.get(
                    f"{base_url}/doc-ai/v1/job/{job_id}/status",
                    headers=headers,
                    timeout=10.0,
                )
                st_resp.raise_for_status()
                st_body = st_resp.json()
                job_state = str(
                    st_body.get("status") or st_body.get("job_state") or ""
                ).lower()
            except httpx.HTTPError:
                continue
            if job_state in terminal:
                break

        if job_state not in {"completed", "partially_completed"}:
            raise OCRError(f"OCR job ended with status: {job_state or 'timeout'}")

        # Try structured /results endpoint first
        try:
            res_resp = await self._http.get(
                f"{base_url}/doc-ai/v1/job/{job_id}/results",
                headers=headers,
                timeout=15.0,
            )
            if res_resp.status_code == 200:
                parts: list[str] = []
                _collect_text_from_json(res_resp.json(), parts)
                text = "\n\n".join(parts).strip()
                if text:
                    return text
        except httpx.HTTPError:
            pass

        # Fallback to presigned /download-url ZIP archive
        try:
            dl_meta = await self._http.get(
                f"{base_url}/doc-ai/v1/job/{job_id}/download-url",
                headers=headers,
                timeout=15.0,
            )
            dl_meta.raise_for_status()
            dl_url = str(dl_meta.json().get("url") or "").strip()
            if not dl_url:
                raise OCRError("OCR download URL was empty.")
            zip_resp = await self._http.get(dl_url, timeout=20.0)
            zip_resp.raise_for_status()
            text = _extract_text_from_zip(zip_resp.content)
        except httpx.HTTPError as exc:
            raise OCRError(f"OCR result download failed: {type(exc).__name__}") from exc
        except zipfile.BadZipFile as exc:
            raise OCRError("OCR returned an invalid output archive.") from exc

        if not text:
            raise OCRError("OCR completed but no text was extracted.")
        return text


async def analyze_document_for_vault(
    raw_text: str,
    filename: str,
    llm_client: LLMProtocol,
) -> dict[str, Any]:
    """Suggest title, search tags, verbatim cleaned text, and medicine reminder drafts."""
    fallback_title = (
        filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
        if filename
        else "Uploaded Document"
    )
    system_prompt = (
        "You help a family caretaker organize a scanned document for an elder's voice vault. "
        "CRITICAL: Copy ALL numbers, dosages, units, dates, receipt IDs, names, and phone numbers "
        "EXACTLY verbatim from the OCR text. NEVER round, invent, or drop any medical dose. "
        "Respond strictly as JSON with keys:\n"
        '{"title": string, "tags": [string], "cleaned_text": string, '
        '"suggested_reminders": [{"title": string, "message": string, "time_ist": "HH:MM", '
        '"recurrence": "daily"|"once"}]}.\n'
        "Rules:\n"
        "- title: short human-friendly title (e.g. 'Prescription from Dr. Rao').\n"
        "- tags: 3 to 7 simple search keywords an elder might say (e.g. 'BP', 'Amlong', 'tax').\n"
        "- cleaned_text: faithful plain text preserving every number, dosage, unit, and date.\n"
        "- suggested_reminders: ONLY if this is a prescription/medication schedule, suggest "
        "appropriate IST call times (breakfast=08:30, lunch=13:30, dinner=20:30, night=21:00); "
        "each reminder message MUST include the exact medicine name and dosage verbatim "
        "(e.g. 'Take 1 tablet of Tab Dolo 650 mg at night after food for fever'), "
        "never a generic 'Take 1 tablet'; otherwise return []."
    )
    user_prompt = f"Filename: {filename}\n\nRaw document text:\n{raw_text[:6000]}"

    try:
        parsed = await llm_client.chat_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            max_tokens=700,
            timeout_seconds=12.0,
        )
    except LLMError:
        return {
            "title": fallback_title or "Uploaded Document",
            "tags": [],
            "cleaned_text": raw_text.strip(),
            "suggested_reminders": [],
        }

    title = str(parsed.get("title") or "").strip() or fallback_title or "Uploaded Document"
    raw_tags = parsed.get("tags")
    tags = (
        [str(t).strip() for t in raw_tags if str(t).strip()][:10]
        if isinstance(raw_tags, list)
        else []
    )
    cleaned_text = str(parsed.get("cleaned_text") or "").strip() or raw_text.strip()
    raw_rems = parsed.get("suggested_reminders")
    suggested = (
        [r for r in raw_rems if isinstance(r, dict) and r.get("message")]
        if isinstance(raw_rems, list)
        else []
    )
    return {
        "title": title,
        "tags": tags,
        "cleaned_text": cleaned_text,
        "suggested_reminders": suggested[:5],
    }
