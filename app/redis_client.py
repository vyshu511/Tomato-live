"""Redis connections and key names."""
import redis
import redis.asyncio as aioredis

from . import config

r = redis.Redis.from_url(config.REDIS_URL, decode_responses=True, health_check_interval=30)

GEO_KEY = "riders:geo"            # rider positions (GEO set)
SEEN_KEY = "riders:seen"          # rider id -> last ping time (sorted set)
QUEUE_KEY = "dispatch:queue"      # order ids waiting for dispatch (list)


def async_client() -> aioredis.Redis:
    return aioredis.Redis.from_url(config.REDIS_URL, decode_responses=True)


def order_channel(order_id: str) -> str:
    return f"order:{order_id}"


def rider_channel(rider_id: str) -> str:
    return f"rider:{rider_id}"
