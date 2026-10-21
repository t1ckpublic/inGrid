"""inGrid Agent — REST API。

OCR（RapidOCR）+ LLM/RAG（references 法规知识库）跨境电商多语种合规审查服务。
"""
from __future__ import annotations

import time
from typing import Any

from fastapi import FastAPI, HTTPException, File, Form, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from . import db, engine
from .config import IMAGES_DIR
from .pipeline import image_review, llm, ocr, rag, report, review
from .uploads import ImageUploadLimitMiddleware

app = FastAPI(title="inGrid Agent", version="2.0.0")
app.add_middleware(ImageUploadLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    engine.mark_interrupted()


# ---------------- 请求模型 ----------------

class ExactScanIn(BaseModel):
    target: str


class SearchScanIn(BaseModel):
    platform: str
    keyword: str


class PageScanIn(BaseModel):
    """浏览器扩展直供：当前页的 URL 与完整 HTML 源码。"""
    url: str
    html: str


class ReviewIn(BaseModel):
    text: str
    platform: str | None = None


class TestIn(BaseModel):
    kind: str = "llm"
    provider: str | None = None
    baseUrl: str | None = None
    endpoint: str | None = None
    apiKey: str | None = None
    model: str | None = None


# ---------------- 组装辅助 ----------------

def _summary(rec: dict) -> dict:
    task, products = rec["task"], rec["productList"]
    # 商品名：抽取成功后 product.name 会被更新为真实标题；未抽取时退回目标 URL
    product_name = ""
    if products:
        candidate = products[0].get("name") or ""
        product_name = candidate if candidate and candidate != products[0].get("url") else ""
    return {
        "id": task["id"], "type": task["type"], "status": task["status"],
        "target": task.get("target"), "platform": task.get("platform"),
        "keyword": task.get("keyword"), "productName": product_name,
        "source": task.get("source") or "url",
        "createdAt": task.get("createdAt"), "startedAt": task.get("startedAt"),
        "finishedAt": task.get("finishedAt"), "progress": task.get("progress", 0),
        "productCount": len(products),
        "completedCount": task.get("completedProducts", 0),
        "pendingCount": task.get("pendingProducts", 0),
        "failedCount": task.get("failedProducts", 0),
        "findingCount": task.get("findingsCount", 0),
        "coverage": task.get("coverage"),
    }


def _detail(rec: dict) -> dict:
    task, products, findings = rec["task"], rec["productList"], rec["findingList"]
    stats = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Info": 0}
    for f in findings:
        if f.get("severity") in stats:
            stats[f["severity"]] += 1
    order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}
    findings = sorted(findings, key=lambda f: order.get(f.get("severity"), 5))
    return {
        "task": task,
        "summary": _summary(rec),
        "products": products,
        "findings": findings,
        "scanStats": {
            "completed": task.get("completedProducts", 0),
            "scanning": sum(1 for p in products if p.get("status") == "scanning"),
            "pending": task.get("pendingProducts", 0),
            "failed": task.get("failedProducts", 0),
        },
        "findingsStats": stats,
    }


def _get_rec_or_404(task_id: str) -> dict:
    rec = db.get_record(task_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Task not found")
    return rec


# ---------------- 健康 ----------------

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "ocr": ocr.ocr_status(),
        "llm": {"configured": llm.llm_configured(db.get_settings())},
        "knowledgeBase": rag.knowledge_stats(),
        "time": int(time.time()),
    }


# ---------------- Token 计量 ----------------

_METRIC_RANGES = {"24h": 24 * 3600, "7d": 7 * 86400, "30d": 30 * 86400}


@app.get("/api/metrics/token-usage")
def token_usage_metrics(span_key: str = Query(default="24h", alias="range")) -> dict[str, Any]:
    """按模型聚合 token 消耗。24h 走小时桶，7d/30d 走日桶（均为本地时区）。

    数据来自 llm.chat 的 usage 埋点（token_usage 表）；没有任何记录时
    models 为空数组，前端据此显示空状态而不是假数据。
    """
    span = _METRIC_RANGES.get(span_key, _METRIC_RANGES["24h"])
    now_s = int(time.time())
    rows = db.token_usage_since((now_s - span) * 1000)

    hourly = span_key == "24h"
    n_buckets = 24 if hourly else (7 if span_key == "7d" else 30)
    buckets: list[dict] = []
    for i in range(n_buckets - 1, -1, -1):
        lt = time.localtime(now_s - i * (3600 if hourly else 86400))
        key = time.strftime("%Y-%m-%d %H", lt) if hourly else time.strftime("%Y-%m-%d", lt)
        label = time.strftime("%H:00", lt) if hourly else f"{lt.tm_mon}/{lt.tm_mday}"
        buckets.append({"key": key, "time": label, "values": {}})

    index = {b["key"]: b for b in buckets}
    totals: dict[str, int] = {}
    by_kind = {"text": 0, "vision": 0}
    for r in rows:
        lt = time.localtime(r["ts"] / 1000)
        key = time.strftime("%Y-%m-%d %H", lt) if hourly else time.strftime("%Y-%m-%d", lt)
        bucket = index.get(key)
        if bucket is None:
            continue
        model, value = r["model"], int(r["total_tokens"])
        bucket["values"][model] = bucket["values"].get(model, 0) + value
        totals[model] = totals.get(model, 0) + value
        if r["kind"] in by_kind:
            by_kind[r["kind"]] += value

    return {
        "range": span_key,
        "bucket": "hour" if hourly else "day",
        "models": sorted(totals, key=lambda m: -totals[m]),
        "points": [{"time": b["time"], "values": b["values"]} for b in buckets],
        "totalsByModel": totals,
        "grandTotal": sum(totals.values()),
        "calls": len(rows),
        "byKind": by_kind,
    }


# ---------------- 扫描任务 ----------------

@app.post("/api/scans/exact", status_code=201)
def create_exact_scan(body: ExactScanIn) -> dict:
    if not body.target or not body.target.strip():
        raise HTTPException(status_code=422, detail="target is required")
    return engine.create_exact(body.target.strip())


@app.post("/api/scans/search", status_code=201)
def create_search_scan(body: SearchScanIn) -> dict:
    if not body.keyword or not body.keyword.strip():
        raise HTTPException(status_code=422, detail="keyword is required")
    return engine.create_search(body.platform, body.keyword.strip())


_MAX_PAGE_HTML = 8 * 1024 * 1024  # 扩展直供 HTML 上限 8MB
_MAX_IMAGE_REQUEST = 34 * 1024 * 1024


def _validate_image_uploads(files: list[UploadFile]) -> list[bytes]:
    from .pipeline import image_review
    blobs: list[bytes] = []
    total = 0
    try:
        if not 1 <= len(files) <= image_review.MAX_FILES:
            raise HTTPException(status_code=422, detail="files must contain 1 to 8 images")
        for upload in files:
            if not upload.filename or len(upload.filename) > 255:
                raise HTTPException(status_code=422, detail="invalid upload filename")
            # 客户端文件名绝不用作存储路径或扩展名
            blob = upload.file.read(image_review.MAX_FILE_BYTES + 1)
            if len(blob) > image_review.MAX_FILE_BYTES:
                raise HTTPException(status_code=413, detail="each image exceeds 8 MiB")
            total += len(blob)
            if total > image_review.MAX_TOTAL_BYTES:
                raise HTTPException(status_code=413, detail="total images exceed 32 MiB")
            normalized = image_review.normalize_image(blob, max_output_bytes=image_review.MAX_TOTAL_BYTES - sum(len(b) for b in blobs))
            if sum(len(b) for b in blobs) + len(normalized) > image_review.MAX_TOTAL_BYTES:
                raise HTTPException(status_code=413, detail="normalized images exceed 32 MiB")
            blobs.append(normalized)
        return blobs
    except HTTPException:
        raise
    except image_review.NormalizedImageTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except image_review.ImageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        for upload in files:
            try:
                upload.file.close()
            except Exception:
                pass


@app.post("/api/scans/images", status_code=201)
async def create_image_scan(
    request: Request,
    files: list[UploadFile] = File(...),
    productName: str = Form(""),
    brand: str = Form(""),
    description: str = Form(""),
    platform: str = Form("Amazon"),
) -> dict:
    from starlette.concurrency import run_in_threadpool

    for value, limit, field in ((productName, 200, "productName"), (brand, 200, "brand"), (description, 10_000, "description"), (platform, 80, "platform")):
        if len(value) > limit:
            raise HTTPException(status_code=422, detail=f"{field} is too long")
    blobs = await run_in_threadpool(_validate_image_uploads, files)
    try:
        return await run_in_threadpool(engine.create_images, blobs, productName.strip(), brand.strip(), description.strip(), platform.strip() or "Amazon")
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to create image scan") from exc


@app.post("/api/scans/page", status_code=201)
def create_page_scan(body: PageScanIn) -> dict:
    """浏览器扩展提交当前页源码，走 exact 流水线（跳过后端抓取，绕过登录/反爬）。"""
    if not body.url or not body.url.strip():
        raise HTTPException(status_code=422, detail="url is required")
    if not body.html or not body.html.strip():
        raise HTTPException(status_code=422, detail="html is required")
    if len(body.html.encode("utf-8", "ignore")) > _MAX_PAGE_HTML:
        raise HTTPException(status_code=413, detail="html too large (>8MB)")
    return engine.create_exact(body.url.strip(), html=body.html, source="extension")


@app.get("/api/scans")
def list_scans() -> list[dict]:
    return [_summary(rec) for rec in db.list_records()]


@app.get("/api/scans/{task_id}")
def get_scan(task_id: str) -> dict:
    return _get_rec_or_404(task_id)["task"]


@app.get("/api/scans/{task_id}/status")
def scan_status(task_id: str) -> dict:
    rec = _get_rec_or_404(task_id)
    task, products = rec["task"], rec["productList"]
    return {
        "id": task["id"], "type": task["type"], "status": task["status"],
        "progress": task.get("progress", 0), "currentStage": task.get("currentStage"),
        "target": task.get("target"), "platform": task.get("platform"),
        "keyword": task.get("keyword"), "stages": task.get("stages"),
        "discovery": task.get("discovery"), "coverage": task.get("coverage"), "error": task.get("error"),
        "counts": {
            "completed": task.get("completedProducts", 0),
            "scanning": sum(1 for p in products if p.get("status") == "scanning"),
            "pending": task.get("pendingProducts", 0),
            "failed": task.get("failedProducts", 0),
            "discovered": (task.get("discovery") or {}).get("productsDiscovered", len(products)),
            "findings": task.get("findingsCount", 0),
        },
    }


@app.post("/api/scans/{task_id}/stop")
def stop_scan(task_id: str) -> dict:
    task = engine.stop(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.post("/api/scans/{task_id}/resume")
def resume_scan(task_id: str) -> dict:
    task = engine.resume(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.delete("/api/scans/{task_id}")
def delete_scan(task_id: str) -> dict:
    return _delete_task(task_id, "Task not found")


@app.delete("/api/reports/{task_id}")
def delete_report(task_id: str) -> dict:
    return _delete_task(task_id, "Report not found")


def _delete_task(task_id: str, not_found: str) -> dict:
    rec = db.get_record(task_id)
    if not rec:
        raise HTTPException(status_code=404, detail=not_found)
    if rec["task"].get("type") == "images":
        engine.delete_images(task_id)
        return {"ok": True}
    # 先停掉可能存活的后台线程并等其退出，否则线程会继续 save_product 复活已删数据
    engine.halt(task_id)
    # 一并清理落盘的商品图，避免数据卷随删除任务数无限膨胀
    import shutil

    for p in rec["productList"]:
        shutil.rmtree(IMAGES_DIR / str(p.get("id")), ignore_errors=True)
    db.delete_record(task_id)
    return {"ok": True}


# ---------------- 报告 ----------------

@app.get("/api/reports")
def list_reports() -> list[dict]:
    return [_summary(rec) for rec in db.list_records()]


@app.get("/api/reports/{task_id}")
def report_detail(task_id: str) -> dict:
    return _detail(_get_rec_or_404(task_id))


@app.get("/api/reports/{task_id}/html", response_class=HTMLResponse)
def report_html(task_id: str) -> HTMLResponse:
    html = report.render_report_html(task_id)
    if html is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return HTMLResponse(
        content=html,
        headers={"Content-Disposition": f'attachment; filename="{task_id}-compliance-review.html"'},
    )


# ---------------- 产品 / findings ----------------

@app.get("/api/products/{product_id}")
def get_product(product_id: str) -> dict:
    hit = db.find_product(product_id)
    if not hit:
        raise HTTPException(status_code=404, detail="Product not found")
    return hit[0]


@app.get("/api/products/{product_id}/ocr")
def get_product_ocr(product_id: str) -> list[dict]:
    hit = db.find_product(product_id)
    if not hit:
        raise HTTPException(status_code=404, detail="Product not found")
    return hit[0].get("ocr") or []


@app.get("/api/products/{product_id}/findings")
def get_product_findings(product_id: str) -> list[dict]:
    return db.product_findings(product_id)


@app.get("/api/products/{product_id}/images/{filename}")
def get_product_image(product_id: str, filename: str) -> FileResponse:
    """返回扫描时下载/生成的商品图。"""
    import re

    if not re.fullmatch(r"[\w.\-]+\.(png|jpg|jpeg|webp|gif)", filename, re.I):
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not db.find_product(product_id):
        raise HTTPException(status_code=404, detail="Product not found")
    path = IMAGES_DIR / product_id / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/findings/{finding_id}")
def get_finding(finding_id: str) -> dict:
    finding = db.find_finding(finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    return finding


# ---------------- 设置 ----------------

@app.get("/api/settings")
def get_settings() -> dict:
    return db.get_settings()


@app.put("/api/settings")
def put_settings(settings: dict) -> dict:
    return db.save_settings(settings)


@app.post("/api/settings/test")
def test_connection(body: TestIn) -> dict:
    if body.kind == "ocr":
        started = time.monotonic()
        status = ocr.ocr_status()
        return {
            "ok": status["ok"],
            "latencyMs": int((time.monotonic() - started) * 1000),
            "message": status["message"],
        }
    if body.kind == "agent":
        return {"ok": True, "latencyMs": 0, "message": "Agent service online (self-check)"}
    if body.kind == "vision":
        return image_review.test_connection({"vision": {
            "provider": body.provider or "OpenAI-compatible", "apiKey": body.apiKey or "",
            "baseUrl": body.baseUrl or "", "model": body.model or "",
        }})
    settings = {
        "llm": {
            "provider": body.provider or "OpenAI",
            "apiKey": body.apiKey or "",
            "baseUrl": body.baseUrl or "",
            "model": body.model or "gpt-4o-mini",
        }
    }
    return llm.test_connection(settings)


# ---------------- 文本直审 ----------------

@app.post("/api/review")
def quick_review(body: ReviewIn) -> dict:
    if not body.text or not body.text.strip():
        raise HTTPException(status_code=422, detail="text is required")
    settings = db.get_settings()
    findings = review.review_text(body.text.strip(), body.platform or "Amazon", settings, lambda: db.uid("FND"))
    counts = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Info": 0}
    for f in findings:
        if f.get("severity") in counts:
            counts[f["severity"]] += 1
    return {
        "overall": {"level": review.overall_level(findings), "counts": counts, "findingCount": len(findings)},
        "findings": findings,
        "coverage": review.coverage_statement(settings, ocr_used=False),
    }
