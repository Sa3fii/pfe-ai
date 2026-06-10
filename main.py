import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.attrition import attrition_router
from api.health import health_router
from db.session import init_db
from messaging.consumer import start_consumer
from services.minio_client import minio_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Starting Python AI service...")

    try:
        await init_db()
        print("Database connected")
    except Exception as exc:
        print(f"WARNING: Database unavailable at startup: {exc}")

    try:
        minio_client.check_bucket()
        print("MinIO connected")
    except Exception as exc:
        print(f"WARNING: MinIO unavailable at startup: {exc}")

    consumer_task = asyncio.create_task(start_consumer(app.state))
    app.state.consumer_task = consumer_task
    print("RabbitMQ consumer started")

    yield

    consumer_task.cancel()
    try:
        await consumer_task
    except asyncio.CancelledError:
        pass

    print("Python AI service stopped")


app = FastAPI(title="Digital Twin AI Service", lifespan=lifespan)

app.include_router(health_router, tags=["health"])
app.include_router(attrition_router, prefix="/api", tags=["attrition"])
