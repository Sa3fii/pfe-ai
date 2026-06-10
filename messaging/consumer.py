import asyncio

import aio_pika
from pydantic import ValidationError

from config.settings import settings
from db.session import get_session
from messaging.publisher import publish_result
from messaging.schemas import PlanJobMessage, PlanResultMessage
from services.planner import run_planning_job

REQUEST_QUEUE = "ai.plan.request"
RESULT_QUEUE = "ai.plan.result"
DEAD_QUEUE = "ai.plan.dead"

MAX_RETRIES = 5
RETRY_DELAY = 5


async def start_consumer(app_state) -> None:
    connection: aio_pika.abc.AbstractRobustConnection | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            print(f"RabbitMQ connection attempt {attempt}/{MAX_RETRIES}...")
            connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
            print("RabbitMQ connected")
            break
        except Exception as exc:
            print(f"RabbitMQ connection attempt {attempt} failed: {exc}")
            if attempt == MAX_RETRIES:
                raise
            await asyncio.sleep(RETRY_DELAY)

    async with connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=1)

        await channel.declare_queue(REQUEST_QUEUE, durable=True)
        await channel.declare_queue(RESULT_QUEUE, durable=True)
        await channel.declare_queue(DEAD_QUEUE, durable=True)

        queue = await channel.get_queue(REQUEST_QUEUE)

        async with queue.iterator() as queue_iter:
            async for message in queue_iter:
                job: PlanJobMessage | None = None
                async with message.process(requeue=False):
                    try:
                        job = PlanJobMessage.model_validate_json(message.body)
                        print(f"[{job.jobId}] Job received")

                        async with get_session() as session:
                            result = await run_planning_job(job, session, channel)

                        print(f"[{job.jobId}] Completed: {result.status}")
                        await publish_result(result, channel)

                    except ValidationError as exc:
                        print(f"Invalid message format: {exc}")
                        raise

                    except Exception as exc:
                        print(f"Unexpected error processing job: {exc}")
                        await publish_result(
                            PlanResultMessage(
                                jobId=job.jobId if job else "unknown",
                                status="FAILED",
                                errorMessage=str(exc),
                            ),
                            channel,
                        )
