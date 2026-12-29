from __future__ import annotations

import os
from typing import Any

import modal

APP_NAME = os.environ.get("MODAL_APP_NAME", "birbal-backend")
SECRET_NAME = os.environ.get("MODAL_SECRET_NAME", "birbal-secrets")

app = modal.App(APP_NAME)
data_volume = modal.Volume.from_name("birbal-data", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "fastapi>=0.115.0",
        "uvicorn[standard]>=0.32.0",
        "httpx>=0.28.0",
        "pydantic>=2.10.0",
        "pydantic-settings>=2.7.0",
        "python-dotenv>=1.0.1",
        "python-multipart>=0.0.12",
    )
    .add_local_python_source("birbal_backend")
    .add_local_dir("birbal_backend/web", remote_path="/root/birbal_backend/web")
)


@app.function(
    image=image,
    secrets=[modal.Secret.from_name("Sarvam")],
    timeout=25,
)
async def trigger_sarvam_outbound(
    payload: dict[str, Any],
    org_id: str,
    workspace_id: str,
) -> dict[str, Any]:
    """Stateless outbound dialer using Modal secret 'Sarvam' (Workspace API key)."""
    from birbal_backend.outbound import call_sarvam_instant_outbound

    workspace_key = (os.getenv("SARVAM_API_KEY") or "").strip()
    return await call_sarvam_instant_outbound(payload, workspace_key, org_id, workspace_id)


@app.function(
    image=image,
    secrets=[modal.Secret.from_name(SECRET_NAME)],
    volumes={"/data": data_volume},
    min_containers=1,
    max_containers=1,
    scaledown_window=300,
    timeout=60,
)
@modal.concurrent(max_inputs=100)
@modal.asgi_app()
def fastapi_app():
    from birbal_backend.app import create_app
    from birbal_backend.config import Settings
    from birbal_backend.sqlite_store import SqliteStore

    settings = Settings(DATA_DIR="/data")
    store = SqliteStore(data_dir="/data", commit_fn=data_volume.commit.aio)

    async def modal_outbound_caller(payload: dict[str, Any]) -> dict[str, Any]:
        return await trigger_sarvam_outbound.remote.aio(
            payload,
            settings.sarvam_org_id,
            settings.sarvam_workspace_id,
        )

    return create_app(
        settings=settings,
        store=store,
        outbound_caller=modal_outbound_caller,
    )


@app.function(
    image=image,
    secrets=[modal.Secret.from_name(SECRET_NAME)],
    schedule=modal.Cron("* * * * *", timezone="Asia/Kolkata"),
    timeout=30,
)
async def reminder_cron_worker() -> dict[str, Any]:
    """Every-minute IST cron triggering due reminders on the single-writer FastAPI app."""
    import httpx

    from birbal_backend.config import Settings

    settings = Settings()
    base = settings.app_base_url.rstrip("/")
    admin_key = settings.admin_api_key.strip()
    if not base or not admin_key:
        return {"skipped": True}
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            f"{base}/admin/reminders/dispatch-due",
            headers={"X-Admin-Key": admin_key},
        )
        resp.raise_for_status()
        return resp.json()
