"""Cross site request protection for cookie authenticated requests.

State changing requests must carry the header X-Ariadne-Client (a cross site form cannot set
custom headers) and, when the browser sends an Origin, it must be the configured web origin.
Cookies are SameSite=Lax as a second layer.
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from ariadne.core.config import get_settings

SAFE = {"GET", "HEAD", "OPTIONS"}
CLIENT_HEADER = "x-ariadne-client"


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in SAFE and request.url.path.startswith("/api/"):
            if not request.headers.get(CLIENT_HEADER):
                return JSONResponse({"detail": "Missing X-Ariadne-Client header."}, status_code=403)
            origin = request.headers.get("origin")
            if origin and origin.rstrip("/") != get_settings().web_origin.rstrip("/"):
                return JSONResponse({"detail": "Cross origin request refused."}, status_code=403)
        return await call_next(request)
