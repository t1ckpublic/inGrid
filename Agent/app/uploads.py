"""Bound real multipart body bytes before FastAPI/Starlette parse any uploads."""
from __future__ import annotations

import tempfile

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from .pipeline.image_review import MAX_REQUEST_BYTES


class ImageUploadLimitMiddleware:
    """Spool a bounded body first, including chunked requests with lying headers.

    This deliberately precedes multipart parsing: no parser-owned temporary files
    exist on a 413, and request bodies beyond the cap never reach the route.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") != "/api/scans/images":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        raw_length = headers.get(b"content-length")
        if raw_length:
            try:
                length = int(raw_length)
                if length < 0:
                    raise ValueError
            except ValueError:
                return await JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)(scope, receive, send)
            if length > MAX_REQUEST_BYTES:
                return await JSONResponse({"detail": "multipart request exceeds 34 MiB"}, status_code=413)(scope, receive, send)
        with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as body:
            total = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > MAX_REQUEST_BYTES:
                    return await JSONResponse({"detail": "multipart request exceeds 34 MiB"}, status_code=413)(scope, receive, send)
                await run_in_threadpool(body.write, chunk)
                if not message.get("more_body", False):
                    break
            body.seek(0)
            remaining = total

            async def bounded_receive():
                nonlocal remaining
                if remaining:
                    chunk = await run_in_threadpool(body.read, 64 * 1024)
                    remaining -= len(chunk)
                    return {"type": "http.request", "body": chunk, "more_body": remaining > 0}
                return {"type": "http.request", "body": b"", "more_body": False}

            await self.app(scope, bounded_receive, send)
