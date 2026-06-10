import asyncio

import aio_pika
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from config.settings import settings
from db.session import engine
from services.minio_client import minio_client

health_router = APIRouter()

TIMEOUT = 3.0


async def _check_rabbitmq() -> str:
    try:
        conn = await asyncio.wait_for(
            aio_pika.connect(settings.RABBITMQ_URL),
            timeout=TIMEOUT,
        )
        await conn.close()
        return "connected"
    except Exception:
        return "disconnected"


async def _check_database() -> str:
    try:
        async def _query():
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

        await asyncio.wait_for(_query(), timeout=TIMEOUT)
        return "connected"
    except Exception:
        return "disconnected"


async def _check_minio() -> str:
    try:
        async def _bucket_check():
            exists = await asyncio.to_thread(
                minio_client._client.bucket_exists,
                settings.MINIO_BUCKET,
            )
            if not exists:
                raise RuntimeError("Bucket does not exist")

        await asyncio.wait_for(_bucket_check(), timeout=TIMEOUT)
        return "connected"
    except Exception:
        return "disconnected"


@health_router.get("/health")
async def health_check():
    rabbitmq_status, db_status, minio_status = await asyncio.gather(
        _check_rabbitmq(),
        _check_database(),
        _check_minio(),
        return_exceptions=False,
    )

    all_ok = all(
        s == "connected" for s in (rabbitmq_status, db_status, minio_status)
    )

    body = {
        "status": "ok" if all_ok else "degraded",
        "rabbitmq": rabbitmq_status,
        "database": db_status,
        "minio": minio_status,
    }

    return JSONResponse(content=body, status_code=200 if all_ok else 503)
