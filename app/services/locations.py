"""Rider positions live only in Redis, so a ping never writes to PostgreSQL."""
import json
import time

from .. import config
from ..redis_client import GEO_KEY, SEEN_KEY, r, rider_channel

# Remove silent riders atomically, so a ping arriving mid-sweep is never deleted.
_PRUNE = r.register_script("""
local stale = redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', ARGV[1], 'LIMIT', 0, 500)
for _, id in ipairs(stale) do
  redis.call('ZREM', KEYS[1], id)
  redis.call('ZREM', KEYS[2], id)
end
return #stale
""")


def record_ping(rider_id: str, lat: float, lng: float) -> float:
    now = time.time()
    pipe = r.pipeline(transaction=True)
    pipe.geoadd(GEO_KEY, (lng, lat, rider_id))
    pipe.zadd(SEEN_KEY, {rider_id: now})
    pipe.publish(rider_channel(rider_id), json.dumps({"lat": lat, "lng": lng, "at": now}))
    pipe.execute()
    return now


def position(rider_id: str) -> dict | None:
    """Current position, or None if the rider is offline (silent too long)."""
    seen = r.zscore(SEEN_KEY, rider_id)
    if seen is None or time.time() - seen >= config.OFFLINE_AFTER_SECONDS:
        return None
    pos = r.geopos(GEO_KEY, rider_id)[0]
    return {"lat": pos[1], "lng": pos[0], "at": seen} if pos else None


def nearest_online(lat: float, lng: float, limit: int = 200) -> list[str]:
    """Online rider ids within the dispatch radius, nearest first."""
    prune()
    return r.geosearch(GEO_KEY, longitude=lng, latitude=lat, radius=config.DISPATCH_RADIUS_KM,
                       unit="km", sort="ASC", count=limit)


def prune() -> int:
    return _PRUNE(keys=[GEO_KEY, SEEN_KEY], args=[time.time() - config.OFFLINE_AFTER_SECONDS])
