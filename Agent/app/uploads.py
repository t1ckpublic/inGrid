"""在 FastAPI/Starlette 解析任何上传之前，先按真实字节数限制 multipart 请求体。"""
from __future__ import annotations

import tempfile

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from .pipeline.image_review import MAX_REQUEST_BYTES

# 统一扫描同时携带页面源码（≤8 MiB）与截图切片（≤32 MiB），上限相应放宽
UNIFIED_EXTRA_BYTES = 8 * 1024 * 1024


def _limit_for(path: str) -> int | None:
    """按路径取上限。运行时读取 MAX_REQUEST_BYTES，不把数值固化在导入期。"""
    if path == "/api/scans/images":
        return MAX_REQUEST_BYTES
    if path == "/api/scans/unified":
        return MAX_REQUEST_BYTES + UNIFIED_EXTRA_BYTES
    return None


class ImageUploadLimitMiddleware:
    """先把请求体按上限缓存下来，包括 Content-Length 造假的 chunked 请求。

    刻意先于 multipart 解析执行：413 时不存在解析器持有的临时文件，
    超过上限的请求体永远到不了路由处理函数。
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        limit = _limit_for(scope.get("path") or "")
        if scope["type"] != "http" or scope.get("method") != "POST" or limit is None:
            return await self.app(scope, receive, send)
        too_large = f"multipart request exceeds {limit // (1024 * 1024)} MiB"
        headers = dict(scope.get("headers", []))
        raw_length = headers.get(b"content-length")
        if raw_length:
            try:
                length = int(raw_length)
                if length < 0:
                    raise ValueError
            except ValueError:
                return await JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)(scope, receive, send)
            if length > limit:
                return await JSONResponse({"detail": too_large}, status_code=413)(scope, receive, send)
        with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as body:
            total = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > limit:
                    return await JSONResponse({"detail": too_large}, status_code=413)(scope, receive, send)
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
