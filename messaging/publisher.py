import aio_pika

from messaging.schemas import PlanProgressMessage, PlanResultMessage


async def publish_result(
    result: PlanResultMessage,
    channel: aio_pika.abc.AbstractChannel,
) -> None:
    body = result.model_dump_json().encode()
    message = aio_pika.Message(
        body=body,
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        content_type="application/json",
    )
    await channel.default_exchange.publish(
        message,
        routing_key="ai.plan.result",
    )


async def publish_progress(
    progress: PlanProgressMessage,
    channel: aio_pika.abc.AbstractChannel,
) -> None:
    body = progress.model_dump_json().encode()
    message = aio_pika.Message(
        body=body,
        content_type="application/json",
    )
    await channel.default_exchange.publish(
        message,
        routing_key="ai.plan.progress",
    )
