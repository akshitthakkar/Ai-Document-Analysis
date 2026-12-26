from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from shared.cache.redis_client import RateLimiter
from shared.config.settings import settings

_limiter=RateLimiter(limit=settings.RATE_LIMIT_PER_MINUTE,window_seconds=60)

class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request:Request, call_next):
        # Authorization is caller-controlled. Using the raw bearer value here
        # lets a caller rotate header contents to obtain fresh rate-limit
        # buckets and also leaks credentials into Redis key names. Use the
        # transport client address; configure trusted proxy handling at the
        # ASGI edge when deploying behind a reverse proxy.
        identity=request.client.host if request.client else "unknown"
        allowed,remaining=await _limiter.is_allowed(identity)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"error":"RateLimitExceeded","message":"Too many requests,slow down."}
            )
        response=await call_next(request)
        response.headers["X-Ratelimit-Remaining"]=str(remaining)
        return response
    