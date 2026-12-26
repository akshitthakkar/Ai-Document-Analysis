from unittest.mock import AsyncMock

import pytest

from shared.cache.redis_client import RateLimiter, _RATE_LIMIT_SCRIPT


@pytest.mark.asyncio
async def test_rate_limiter_uses_atomic_increment_and_expiry():
    limiter = RateLimiter.__new__(RateLimiter)
    limiter.limit = 5
    limiter.window_seconds = 60
    limiter._redis = type("FakeRedis", (), {})()
    limiter._redis.eval = AsyncMock(return_value=3)

    allowed, remaining = await limiter.is_allowed("127.0.0.1")

    assert allowed is True
    assert remaining == 2
    limiter._redis.eval.assert_awaited_once_with(
        _RATE_LIMIT_SCRIPT, 1, "ratelimit:127.0.0.1", 60
    )


@pytest.mark.asyncio
async def test_rate_limiter_blocks_requests_above_limit():
    limiter = RateLimiter.__new__(RateLimiter)
    limiter.limit = 2
    limiter.window_seconds = 60
    limiter._redis = type("FakeRedis", (), {})()
    limiter._redis.eval = AsyncMock(return_value=3)

    allowed, remaining = await limiter.is_allowed("127.0.0.1")

    assert allowed is False
    assert remaining == 0
