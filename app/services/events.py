"""Publish 'something changed' notices and queue dispatch work. Call only AFTER commit."""
import logging

from redis import RedisError

from ..redis_client import QUEUE_KEY, order_channel, r

log = logging.getLogger("tomato")


def order_changed(order_id: str, dispatch: bool = False) -> None:
    # The database is already committed. If Redis fails here, the worker's sweep
    # and the SSE refresh pick the change up, so the request must not fail.
    try:
        if dispatch:
            r.lpush(QUEUE_KEY, order_id)
        r.publish(order_channel(order_id), "changed")
    except RedisError:
        log.exception("could not publish change for order %s", order_id)
