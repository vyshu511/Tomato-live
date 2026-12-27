"""Server-Sent Events: a snapshot on connect, then one on every status change or rider ping."""
import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from ..db import SessionLocal
from ..redis_client import async_client, order_channel, rider_channel
from ..security import Actor, current_actor
from ..services import tracking

router = APIRouter(prefix="/api/orders", tags=["tracking"])
REFRESH_SECONDS = 15  # heartbeat; also heals any missed pub/sub message


def _check(order_id: str, actor: Actor) -> None:
    with SessionLocal() as db:
        tracking.viewable_order(db, order_id, actor)


@router.get("/{order_id}/track")
async def track(order_id: str, request: Request, actor: Actor = Depends(current_actor)):
    await run_in_threadpool(_check, order_id, actor)

    async def stream():
        client = async_client()
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        followed = None
        try:
            # Subscribe before reading, so no change can slip between the two.
            await pubsub.subscribe(order_channel(order_id))
            snap = await run_in_threadpool(tracking.snapshot, order_id)
            loop = asyncio.get_running_loop()
            while True:
                if snap["rider_id"] != followed:
                    if followed:
                        await pubsub.unsubscribe(rider_channel(followed))
                    followed = snap["rider_id"]
                    if followed:
                        await pubsub.subscribe(rider_channel(followed))
                        snap = await run_in_threadpool(tracking.snapshot, order_id)
                yield f"event: update\ndata: {json.dumps(tracking.public(snap))}\n\n"
                if snap["status"] in ("DELIVERED", "CANCELLED"):
                    return
                deadline = loop.time() + REFRESH_SECONDS
                message = None
                while message is None and loop.time() < deadline:
                    message = await pubsub.get_message(timeout=1.0)
                    if await request.is_disconnected():
                        return
                if message and message["channel"].startswith("rider:"):
                    snap = tracking.with_rider(snap, json.loads(message["data"]))
                else:
                    snap = await run_in_threadpool(tracking.snapshot, order_id)
        finally:
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
