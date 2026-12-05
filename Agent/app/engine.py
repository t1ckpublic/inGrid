"""后台扫描引擎：exact / search / images / unified 流水线，支持 stop / resume 与并发控制。"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import db
from .pipeline import demo, discover, fetch, image_review, llm, llm_rules, ocr, review, rewrite, synthesis

EXACT_STAGES = [
    "URL validation", "Page discovery", "Product identification", "Product information extraction",
    "Image extraction", "OCR processing", "AI compliance analysis", "Report generation",
]
PRODUCT_STAGES = [
    "Page fetch", "Product extraction", "Text extraction", "Image extraction",
    "OCR", "Content analysis", "AI compliance analysis", "Finding generation",
]

_lock = threading.Lock()
_image_lifecycle_lock = threading.RLock()
_threads: dict[str, threading.Thread] = {}
_stops: dict[str, threading.Event] = {}
_pending_html: dict[str, str] = {}  # 扩展直供的页面源码：进程内传递，不落库
_task_settings: dict[str, dict] = {}  # 创建/恢复任务时快照的用户设置（含密钥，仅进程内）


def _settings_for(task_id: str, task: dict) -> dict:
    """优先用任务创建时的设置快照；进程重启后回退到任务属主的当前设置。"""
    settings = _task_settings.get(task_id)
    if settings is None:
        settings = db.get_settings(task.get("ownerId"))
        _task_settings[task_id] = settings
    return settings


def _exclude_rules(settings: dict) -> tuple[list[str], list[str]]:
    """图片排除规则：URL 子串（下载前）+ OCR 文本关键词（OCR 后）。"""
    scanner = settings.get("scanner") or {}

    def lines(value) -> list[str]:
        return [x.strip() for x in str(value or "").splitlines() if x.strip()]

    return [x.lower() for x in lines(scanner.get("excludeUrlPatterns"))], lines(scanner.get("excludeTextKeywords"))


def _scan_language(settings: dict) -> str:
    """扫描上下文语言：取界面语言（zh/en），未设置时与 LLM 输出语言一致按英文。"""
    return str((settings.get("ui") or {}).get("language") or "en")

_STAGE_PAUSE = 0.45  # 每个阶段之间的节拍，便于 UI 观察进度


# ---------------- 扫描器网络参数：超时 / 重试 / 请求延迟 ----------------

_request_lock = threading.Lock()
_next_request_at = 0.0  # 进程级节流：下一次允许发起请求的时间点（monotonic）


def _scanner_limits(settings: dict) -> tuple[float, int, float]:
    """读取扫描器网络参数：超时秒数、重试次数、请求间隔秒数。"""
    scanner = settings.get("scanner") or {}
    try:
        timeout = max(1.0, float(scanner.get("timeout") or 30000) / 1000.0)
    except (TypeError, ValueError):
        timeout = 30.0
    try:
        retries = max(0, int(scanner.get("retryCount") or 0))
    except (TypeError, ValueError):
        retries = 0
    try:
        delay = max(0.0, float(scanner.get("requestDelay") or 0) / 1000.0)
    except (TypeError, ValueError):
        delay = 0.0
    return timeout, retries, delay


def _throttle(delay: float) -> None:
    """全局请求节流：让并发线程发起的请求也按固定间隔排队（delay<=0 时不限速）。"""
    if delay <= 0:
        return
    global _next_request_at
    with _request_lock:
        now = time.monotonic()
        if _next_request_at > now:
            time.sleep(_next_request_at - now)
            now = time.monotonic()
        _next_request_at = now + delay


def _fetch_page(url: str, settings: dict) -> str:
    """按扫描器设置抓取页面：请求间隔节流 + 失败重试。"""
    timeout, retries, delay = _scanner_limits(settings)
    attempt = 0
    while True:
        _throttle(delay)
        try:
            return fetch.fetch_page(url, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 — 统一按重试策略处理
            attempt += 1
            if attempt > retries:
                raise
            logging.getLogger("engine").warning(
                "page fetch failed (%d/%d) %s: %s", attempt, retries + 1, url[:120], exc)
            time.sleep(min(2.0, 0.4 * attempt))


def _download_image(url: str, settings: dict) -> bytes | None:
    """按扫描器设置下载图片：请求间隔节流，失败（返回 None）时重试。"""
    timeout, retries, delay = _scanner_limits(settings)
    attempt = 0
    while True:
        _throttle(delay)
        blob = fetch.download_image(url, timeout=timeout)
        if blob is not None or attempt >= retries:
            return blob
        attempt += 1
        logging.getLogger("engine").warning(
            "image download failed (%d/%d) %s", attempt, retries + 1, url[:120])
        time.sleep(min(2.0, 0.4 * attempt))


def _new_stages() -> list[dict]:
    return [{"name": n, "status": "pending", "startedAt": None, "finishedAt": None} for n in EXACT_STAGES]


def _stopped(stop: threading.Event) -> bool:
    return stop.is_set()


def _pause(stop: threading.Event, seconds: float = _STAGE_PAUSE) -> bool:
    """节拍等待；期间收到停止信号返回 True。"""
    return stop.wait(seconds)


# ---------------------------------------------------------------- exact

def create_exact(target: str, html: str | None = None, source: str = "url",
                 owner_id: str | None = None, settings: dict | None = None,
                 market: str = "") -> dict:
    """创建精确扫描。html 非空时跳过抓取（浏览器扩展直供页面源码）。"""
    now = db.now_ms()
    # 按 URL 推断平台（扩展直供页面/直接贴商品链接时，报告与审查都要显示真实平台而非 fallback Amazon）
    platform = fetch.platform_name_for(target)
    market = (market or "").strip() or llm_rules.infer_market(target, platform)
    task = {
        "id": db.uid("SCAN"), "type": "exact", "status": "running",
        "createdAt": now, "startedAt": now, "finishedAt": None,
        "target": target, "platform": platform, "market": market, "keyword": None,
        "source": source, "ownerId": owner_id,
        "currentStage": EXACT_STAGES[0], "progress": 0,
        "stages": _new_stages(), "discovery": None,
        "products": [], "findings": [],
        "scannedProducts": 0, "pendingProducts": 1, "failedProducts": 0,
        "completedProducts": 0, "findingsCount": 0,
    }
    product = {
        # 全局唯一：products 表 id 是全局主键，时间戳取模在并行任务下同毫秒会碰撞互覆
        "id": db.uid("PROD"),
        "url": target, "name": target, "platform": platform or "Exact",
        "status": "scanning", "progress": 0, "stage": PRODUCT_STAGES[0],
        "riskLevel": "none", "findingIds": [], "findingCount": 0, "data": {}, "ocr": [],
    }
    task["products"] = [product["id"]]
    if html:
        _pending_html[task["id"]] = html
    task_settings = settings if settings is not None else db.get_settings(owner_id)
    # 扫描开始时解析 LLM 输入规则并记录命中快照（Improvement.md 5.2）；
    # 命中的知识库/提示侧重注入任务级设置，历史任务不受后续规则修改影响
    llm_rules.attach_to_task(task, task_settings, {
        "platform": platform, "market": market, "target": target,
        "productName": product.get("name", ""), "keyword": None,
        "language": _scan_language(task_settings),
    })
    _task_settings[task["id"]] = task_settings
    db.save_record(task, [product], [])
    _launch(task["id"], _run_exact)
    return task


def _set_stage(task: dict, index: int, status: str) -> None:
    stage = task["stages"][index]
    stage["status"] = status
    if status == "running":
        stage["startedAt"] = db.now_ms()
        task["currentStage"] = stage["name"]
        task["progress"] = round(index / len(task["stages"]) * 100)
    elif status in ("completed", "failed"):
        stage["finishedAt"] = db.now_ms()
        if status == "completed":
            task["progress"] = round((index + 1) / len(task["stages"]) * 100)


def _run_exact(task_id: str, stop: threading.Event) -> None:
    rec = db.get_record(task_id)
    if not rec:
        return
    task, product = rec["task"], rec["productList"][0]
    settings = _settings_for(task_id, task)
    # （重）跑前重置：清掉旧 findings，stage 全部回到 pending，保证幂等
    db.clear_findings(task_id)
    task["stages"] = _new_stages()
    task["findings"] = []
    task["findingsCount"] = 0
    product["ocr"] = []
    product["findingIds"] = []
    product["findingCount"] = 0
    product["riskLevel"] = "none"
    product["status"] = "scanning"
    db.save_task(task)
    db.save_product(task_id, product)
    started = 0
    product_findings: list[dict] = []

    def abort() -> None:
        task["status"] = "stopped"
        task["finishedAt"] = db.now_ms()
        for s in task["stages"]:
            if s["status"] == "running":
                s["status"] = "pending"
        task["currentStage"] = None
        db.save_task(task)
        db.save_product(task_id, product)

    try:
        for i in range(started, len(EXACT_STAGES)):
            if _stopped(stop):
                abort()
                return
            _set_stage(task, i, "running")
            product["stage"] = PRODUCT_STAGES[min(i, len(PRODUCT_STAGES) - 1)]
            product["progress"] = min(96, task["progress"])
            db.save_task(task)
            db.save_product(task_id, product)

            name = EXACT_STAGES[i]
            if name == "URL validation":
                product["url"] = fetch.validate_url(task["target"])
                product["name"] = product["url"]
            elif name == "Page discovery":
                # 扩展直供的页面源码优先；否则后端自行抓取
                supplied = _pending_html.pop(task_id, None)
                if supplied:
                    rec["_html"] = supplied
                else:
                    html = _fetch_page(product["url"], settings)
                    rec["_html"] = html  # 仅线程内传递，不落库
            elif name == "Product identification":
                extracted = fetch.extract_product(rec.get("_html", ""), product["url"])
                if not extracted["name"] or extracted["name"] == "Unknown product":
                    raise fetch.FetchError("Page does not look like a product page")
                rec["_extracted"] = extracted
            elif name == "Product information extraction":
                product["data"] = rec["_extracted"]
                product["name"] = rec["_extracted"]["name"]
            elif name == "Image extraction":
                rec["_images"] = []
                rec["_imageFiles"] = []
                for url in rec["_extracted"].pop("imageUrls", [])[:12]:
                    blob = _download_image(url, settings)
                    # 真实图片 + OCR 预过滤（剔除图标/小图，仅商品介绍图进入 OCR）
                    if blob and ocr.is_image_bytes(blob) and ocr.passes_ocr_prefilter(blob):
                        fname = ocr.save_image(product["id"], len(rec["_images"]), blob)
                        rec["_images"].append(blob)
                        rec["_imageFiles"].append(fname)
                product["data"]["images"] = len(rec["_images"])
                product["data"]["imageFiles"] = rec["_imageFiles"]
            elif name == "OCR processing":
                # 仅保留识别到文字的块（无文字的样式图不进结果）；
                # 入库补 status=completed：ocr_image 原始结果不带状态字段，报告会显示「状态未知」
                product["ocr"] = [
                    {**r, "status": "completed"} for idx, blob in enumerate(rec.get("_images", []))
                    if (r := ocr.ocr_image(blob, f"IMG-{idx + 1}", settings)) and r["text"]
                ]
            elif name == "AI compliance analysis":
                product_findings = review.review_product(product, task.get("platform") or "Amazon", settings, lambda: db.uid("FND"))
                db.add_findings(task_id, product_findings)
                product["rewrite"] = rewrite.build_rewrite(product["data"], product_findings, task.get("platform") or "Amazon", settings)
            elif name == "Report generation":
                pass  # HTML 报告在 GET /api/reports/{id}/html 按需渲染

            _set_stage(task, i, "completed")
            db.save_task(task)
            db.save_product(task_id, product)
            if _pause(stop):
                abort()
                return

        task["status"] = "completed"
        task["finishedAt"] = db.now_ms()
        task["progress"] = 100
        task["completedProducts"] = 1
        task["pendingProducts"] = 0
        task["scannedProducts"] = 1
        task["findings"] = [f["id"] for f in product_findings]
        task["findingsCount"] = len(product_findings)
        product["status"] = "completed"
        product["progress"] = 100
        product["stage"] = "Complete"
        product["findingIds"] = task["findings"]
        product["findingCount"] = len(product_findings)
        product["riskLevel"] = review.risk_of(product_findings)
        db.save_task(task)
        db.save_product(task_id, product)
    except Exception as exc:  # noqa: BLE001 — 任务失败要可见
        task["status"] = "failed"
        task["finishedAt"] = db.now_ms()
        task["error"] = f"{type(exc).__name__}: {exc}"
        for s in task["stages"]:
            if s["status"] == "running":
                s["status"] = "failed"
        product["status"] = "failed"
        product["stage"] = PRODUCT_STAGES[min(task["progress"] * len(PRODUCT_STAGES) // 100, len(PRODUCT_STAGES) - 1)]
        db.save_task(task)
        db.save_product(task_id, product)


# ---------------------------------------------------------------- search

def create_search(platform: str, keyword: str,
                  owner_id: str | None = None, settings: dict | None = None,
                  market: str = "") -> dict:
    now = db.now_ms()
    task = {
        "id": db.uid("SCAN"), "type": "search", "status": "running",
        "createdAt": now, "startedAt": now, "finishedAt": None,
        "target": None, "platform": platform, "market": (market or "").strip(), "keyword": keyword,
        "source": "search", "ownerId": owner_id,
        "currentStage": None, "progress": 0, "stages": None,
        "discovery": {
            "searchPages": 0, "productsDiscovered": 0, "duplicates": 0,
            "invalidResults": 0, "currentPage": 0, "discoveryDone": False,
        },
        "products": [], "findings": [],
        "scannedProducts": 0, "pendingProducts": 0, "failedProducts": 0,
        "completedProducts": 0, "findingsCount": 0,
    }
    task_settings = settings if settings is not None else db.get_settings(owner_id)
    llm_rules.attach_to_task(task, task_settings, {"platform": platform, "keyword": keyword,
                                                  "market": task["market"],
                                                  "language": _scan_language(task_settings)})
    _task_settings[task["id"]] = task_settings
    db.save_record(task, [], [])
    _launch(task["id"], _run_search)
    return task


def _analyze_product(task: dict, product: dict, settings: dict, stop: threading.Event, shared: dict) -> None:
    """搜索扫描的单商品流水线（真实抓取/OCR/审查；demo 商品跳过抓取）。"""
    task_id = task["id"]
    is_demo = product.get("demo", False)

    def advance(pct: int, stage_idx: int) -> bool:
        product["progress"] = pct
        product["stage"] = PRODUCT_STAGES[min(stage_idx, len(PRODUCT_STAGES) - 1)]
        db.save_product(task_id, product)
        return _stopped(stop)

    try:
        product["status"] = "scanning"
        if advance(6, 0):
            return

        if is_demo:
            # demo 商品：图片字节不入库（JSON 不可序列化），经 shared 传递或按 bullets 重渲染
            image_blobs = (shared.get("demoImages") or {}).get(product["id"])
            if image_blobs is None:
                lines = [str(x) for x in (product["data"].get("bullets") or [])[:4]] or [product["name"]]
                image_blobs = [demo.render_text_image(lines)]
            extracted = product["data"]
            advance(30, 3)
        else:
            html = _fetch_page(product["url"], settings)
            if advance(25, 1):
                return
            extracted = fetch.extract_product(html, product["url"])
            if advance(45, 3):
                return
            image_blobs = []
            image_files = []
            for url in extracted.pop("imageUrls", [])[:6]:
                blob = _download_image(url, settings)
                if blob and ocr.is_image_bytes(blob) and ocr.passes_ocr_prefilter(blob):
                    image_files.append(ocr.save_image(product["id"], len(image_blobs), blob))
                    image_blobs.append(blob)
            extracted["images"] = len(image_blobs)
            extracted["imageFiles"] = image_files

        if _stopped(stop):
            return
        product["data"] = extracted
        product["name"] = extracted.get("name") or product["name"]
        if is_demo:
            image_files = []
            for idx, blob in enumerate(image_blobs):
                image_files.append(ocr.save_image(product["id"], idx, blob))
            product["data"]["imageFiles"] = image_files
            product["data"]["images"] = len(image_files)
        advance(60, 4)

        # 入库补 status=completed：ocr_image 原始结果不带状态字段，报告会显示「状态未知」
        product["ocr"] = [
            {**r, "status": "completed"} for idx, blob in enumerate(image_blobs)
            if (r := ocr.ocr_image(blob, f"IMG-{idx + 1}", settings)) and r["text"]
        ]
        if advance(78, 6):
            return
        db.save_product(task_id, product)

        findings = review.review_product(product, task.get("platform") or "Amazon", settings, lambda: db.uid("FND"))
        db.add_findings(task_id, findings)
        product["rewrite"] = rewrite.build_rewrite(product["data"], findings, task.get("platform") or "Amazon", settings)
        with _lock:
            shared["findings"].extend(f["id"] for f in findings)

        product["status"] = "completed"
        product["progress"] = 100
        product["stage"] = "Complete"
        product["findingIds"] = [f["id"] for f in findings]
        product["findingCount"] = len(findings)
        product["riskLevel"] = review.risk_of(findings)
        db.save_product(task_id, product)
    except Exception as exc:  # noqa: BLE001 — 单商品失败不拖垮整个任务
        product["status"] = "failed"
        product["error"] = f"{type(exc).__name__}: {exc}"
        product["progress"] = 100
        db.save_product(task_id, product)


def _run_search(task_id: str, stop: threading.Event) -> None:
    rec = db.get_record(task_id)
    if not rec:
        return
    task = rec["task"]
    products = rec["productList"]
    settings = _settings_for(task_id, task)
    shared = {"findings": list(task.get("findings") or [])}

    def abort() -> None:
        task["status"] = "stopped"
        task["finishedAt"] = db.now_ms()
        for p in db.get_record(task_id)["productList"]:
            if p["status"] == "scanning":
                p["status"] = "pending"
                p["stage"] = "Pending"
                db.save_product(task_id, p)
        db.save_task(task)

    # ---- 1) 发现阶段（平台搜索页 → DDG → demo 目录；已完成则跳过，支持 resume） ----
    discovery = task["discovery"]
    if not discovery.get("discoveryDone"):
        try:
            hits, channel = ([], "") if _stopped(stop) else discover.discover(task["platform"], task["keyword"])
            if not hits:
                raise RuntimeError("no results")
            discovery["channel"] = channel
            discovery["searchPages"] = max(1, len(hits) // 10 + 1)
            discovery["currentPage"] = discovery["searchPages"]
            discovery["productsDiscovered"] = len(hits)
            for i, hit in enumerate(hits):
                products.append({
                    "id": db.uid("PROD"),
                    "url": hit["url"], "name": hit["name"], "platform": task["platform"],
                    "status": "pending", "progress": 0, "stage": "Pending",
                    "riskLevel": "none", "findingIds": [], "findingCount": 0, "data": {}, "ocr": [],
                })
        except Exception:  # noqa: BLE001 — 发现失败走 demo 目录
            demo_products = demo.build_demo_products(task["platform"], task["keyword"])
            discovery["channel"] = "demo"
            discovery["demoFallback"] = True
            discovery["searchPages"] = 1
            discovery["currentPage"] = 1
            discovery["productsDiscovered"] = len(demo_products)
            shared["demoImages"] = {}
            for i, pdata in enumerate(demo_products):
                image_bytes = pdata.pop("imageBytes", [])  # bytes 不入库
                prod_id = db.uid("PROD")
                shared["demoImages"][prod_id] = image_bytes
                products.append({
                    "id": prod_id,
                    "url": f"demo://catalog/{task['platform'].lower()}/{i}",
                    "name": pdata["name"], "platform": task["platform"],
                    "status": "pending", "progress": 0, "stage": "Pending",
                    "riskLevel": "none", "findingIds": [], "findingCount": 0,
                    "data": pdata, "ocr": [], "demo": True,
                })
        discovery["discoveryDone"] = True
        task["products"] = [p["id"] for p in products]
        db.save_task(task)
        db.save_record(task, products, [])
        if _pause(stop):
            abort()
            return

    # ---- 2) 扫描阶段：并发分析 ----
    pending = [p for p in products if p["status"] in ("pending", "scanning")]
    workers = max(1, int(settings.get("scanner", {}).get("concurrentTasks") or 4))

    # 扫描正常结束时 stop 不会被 set，watcher 必须有独立退出信号，否则泄漏成永久刷库线程
    done = threading.Event()

    def track_progress() -> None:
        while not stop.is_set() and not done.wait(0.5):
            _refresh_search_progress(task_id, shared)

    watcher = threading.Thread(target=track_progress, daemon=True)
    watcher.start()
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_analyze_product, task, p, settings, stop, shared) for p in pending]
            for f in futures:
                f.result()
    finally:
        done.set()
        watcher.join(timeout=1.5)
    _refresh_search_progress(task_id, shared)

    if _stopped(stop):
        abort()
        return

    # ---- 3) 收尾 ----
    rec = db.get_record(task_id)
    task = rec["task"]
    products = rec["productList"]
    task["status"] = "completed"
    task["finishedAt"] = db.now_ms()
    task["progress"] = 100
    task["findings"] = shared["findings"]
    task["findingsCount"] = len(shared["findings"])
    _apply_counts(task, products)
    db.save_task(task)


def _apply_counts(task: dict, products: list[dict]) -> None:
    completed = sum(1 for p in products if p["status"] == "completed")
    scanning = sum(1 for p in products if p["status"] == "scanning")
    pending = sum(1 for p in products if p["status"] == "pending")
    failed = sum(1 for p in products if p["status"] == "failed")
    task["completedProducts"] = completed
    task["pendingProducts"] = pending
    task["failedProducts"] = failed
    task["scannedProducts"] = completed + scanning + failed


def _refresh_search_progress(task_id: str, shared: dict) -> None:
    rec = db.get_record(task_id)
    if not rec:
        return
    task, products = rec["task"], rec["productList"]
    _apply_counts(task, products)
    total = max(len(products), 1)
    scan_pct = (task["completedProducts"] + task["failedProducts"]) / total
    task["progress"] = round((0.3 + scan_pct * 0.7) * 100)
    task["findingsCount"] = len(shared["findings"])
    db.save_task(task)


# ---------------------------------------------------------------- 本地图片

IMAGE_STAGES = ["Image loading", "OCR processing", "Text compliance analysis", "Visual compliance analysis", "Report generation"]


def create_images(blobs: list[bytes], product_name: str = "", brand: str = "", description: str = "", platform: str = "Amazon",
                  owner_id: str | None = None, settings: dict | None = None, market: str = "") -> dict:
    import shutil
    from .config import IMAGES_DIR

    now = db.now_ms()
    product = {
        "id": db.uid("PROD"), "url": "", "name": product_name or "Uploaded product images",
        "platform": platform, "status": "pending", "progress": 0, "stage": IMAGE_STAGES[0],
        "riskLevel": "none", "findingIds": [], "findingCount": 0, "ocr": [], "vision": [], "textReview": [],
        "data": {"name": product_name, "brand": brand, "description": description,
                 "bullets": [], "images": len(blobs), "imageFiles": []},
    }
    task = {
        "id": db.uid("SCAN"), "type": "images", "source": "upload", "status": "running",
        "ownerId": owner_id,
        "createdAt": now, "startedAt": now, "finishedAt": None, "target": product["name"],
        "platform": platform, "market": (market or "").strip(), "keyword": None, "currentStage": IMAGE_STAGES[0], "progress": 0,
        "stages": [{"name": n, "status": "pending", "startedAt": None, "finishedAt": None} for n in IMAGE_STAGES],
        "products": [product["id"]], "findings": [], "scannedProducts": 0,
        "pendingProducts": 1, "failedProducts": 0, "completedProducts": 0, "findingsCount": 0,
        "coverage": image_review.coverage(product),
    }
    # 任务发布与线程注册是一个生命周期操作：
    # 任务一旦可被发现，停止/恢复/删除就必须看到它的第一个停止事件
    with _image_lifecycle_lock:
        try:
            product["data"]["imageFiles"] = [ocr.save_image(product["id"], i, blob) for i, blob in enumerate(blobs)]
            task_settings = settings if settings is not None else db.get_settings(owner_id)
            llm_rules.attach_to_task(task, task_settings, {
                "platform": platform, "productName": product_name, "brand": brand, "description": description,
                "market": task["market"],
                "language": _scan_language(task_settings),
            })
            _task_settings[task["id"]] = task_settings
            db.save_record(task, [product], [])
            _launch(task["id"], _run_images)
        except Exception:
            shutil.rmtree(IMAGES_DIR / product["id"], ignore_errors=True)
            db.delete_record(task["id"])
            raise
    return task


def _run_images(task_id: str, stop: threading.Event) -> None:
    from .config import IMAGES_DIR

    rec = db.get_record(task_id)
    if not rec or not rec["productList"]:
        return
    task, product = rec["task"], rec["productList"][0]
    settings = _settings_for(task_id, task)
    findings: list[dict] = []
    rules_done = False
    # 从不可变的落盘原图整体重跑：一次原子检查点替换全部 findings，
    # 恢复或进程重启后不会产生重复
    task.update(findings=[], findingsCount=0, error=None, completedProducts=0, pendingProducts=1)
    task["stages"] = [{"name": n, "status": "pending", "startedAt": None, "finishedAt": None} for n in IMAGE_STAGES]
    product.update(ocr=[], vision=[], textReview=[], findingIds=[], findingCount=0, riskLevel="none", status="scanning")

    def checkpoint(finished: bool = False) -> bool:
        task["coverage"] = image_review.coverage(product, rules_done, finished)
        task["findings"] = [f["id"] for f in findings]
        task["findingsCount"] = len(findings)
        product.update(findingIds=task["findings"], findingCount=len(findings), riskLevel=review.risk_of(findings))
        return db.save_image_progress(task, product, findings, stop)

    if not checkpoint():
        return
    try:
        blobs = []
        for i, name in enumerate(IMAGE_STAGES):
            if stop.is_set():
                return
            _set_stage(task, i, "running")
            product.update(stage=name, progress=task["progress"])
            if not checkpoint():
                return
            if i == 0:
                for filename in product["data"]["imageFiles"]:
                    if stop.is_set() or not db.get_record(task_id):
                        return
                    blobs.append((IMAGES_DIR / product["id"] / filename).read_bytes())
            elif i == 1:
                for index, blob in enumerate(blobs):
                    if stop.is_set():
                        return
                    product["ocr"].append(image_review.run_ocr(blob, f"IMG-{index + 1}", settings))
                    if not checkpoint():
                        return
            elif i == 2:
                findings = image_review.rule_review(product, task["platform"], lambda: db.uid("FND"))
                rules_done = True
                # 严格的上下文审查：每张图的引用保持独立
                for result in product["ocr"]:
                    if stop.is_set():
                        return
                    if result["status"] != "completed":
                        state = {"imageId": result["imageId"], "status": "failed", "message": "OCR text unavailable"}
                        extra = []
                    elif not result["text"].strip():
                        state = {"imageId": result["imageId"], "status": "not_needed", "message": "No OCR text detected"}
                        extra = []
                    else:
                        extra, state = image_review.model_review(None, result["imageId"], product, result["text"], task["platform"], settings, "llm", lambda: db.uid("FND"))
                    product["textReview"].append(state)
                    findings = image_review.dedupe(findings + extra)
                    if not checkpoint():
                        return
                if product["data"].get("name") or product["data"].get("description"):
                    extra, state = image_review.model_review(None, None, product, "", task["platform"], settings, "llm", lambda: db.uid("FND"))
                    product["textReview"].append(state)
                    findings = image_review.dedupe(findings + extra)
            elif i == 3:
                for index, blob in enumerate(blobs):
                    if stop.is_set():
                        return
                    extra, state = image_review.model_review(blob, f"IMG-{index + 1}", product, product["ocr"][index]["text"], task["platform"], settings, "vision", lambda: db.uid("FND"))
                    product["vision"].append(state)
                    findings = image_review.dedupe(findings + extra)
                    if not checkpoint():
                        return
            _set_stage(task, i, "completed")
            if not checkpoint():
                return
        task.update(status="completed", finishedAt=db.now_ms(), progress=100, currentStage=None,
                    completedProducts=1, pendingProducts=0, scannedProducts=1)
        product.update(status="completed", progress=100, stage="Complete")
        checkpoint(finished=True)
    except Exception:
        task.update(status="failed", finishedAt=db.now_ms(), error="Image processing failed; review incomplete", failedProducts=1, pendingProducts=0)
        product.update(status="failed", stage="Failed")
        for stage in task["stages"]:
            if stage["status"] == "running":
                stage["status"] = "failed"
        checkpoint()


# ---------------------------------------------------------------- 统一扫描

UNIFIED_PAGE_STAGES = [
    "URL validation", "Page discovery", "Product identification", "Product information extraction",
    "Image extraction", "OCR processing", "Page content analysis",
]
UNIFIED_IMAGE_STAGES = ["Image text analysis", "Image visual analysis"]
UNIFIED_TAIL_STAGES = ["Cross-source deduplication", "AI synthesis", "Report generation"]


def _unified_stage_names(mode: str) -> list[str]:
    """按扫描方式展开阶段：图片文字审查（配了任一模型）+ 图片视觉审查（仅视觉模型）。"""
    image_stages = []
    if mode in ("llm", "vision"):
        image_stages.append("Image text analysis")
    if mode == "vision":
        image_stages.append("Image visual analysis")
    return UNIFIED_PAGE_STAGES + image_stages + UNIFIED_TAIL_STAGES


def scan_mode(settings: dict) -> str:
    """按用户已配置的模型决定扫描方式：vision（含图片视觉审查）/ llm（图片 OCR 文字审查）/ rules（纯文字匹配）。"""
    if image_review.configured(settings, "vision"):
        return "vision"
    if llm.llm_configured(settings):
        return "llm"
    return "rules"


def create_unified(target: str, html: str | None = None,
                   product_name: str = "", brand: str = "", description: str = "",
                   platform: str = "", owner_id: str | None = None, settings: dict | None = None,
                   market: str = "") -> dict:
    """统一扫描：滚动加载后的页面源码直送后端（等价原「页面直送」），不再滚动截图。

    后端从页面源码提取商品图片并审查：有视觉模型 → 图片送视觉模型 + OCR 图片文字送语言模型
    （双重检测）；只有语言模型 → OCR 图片文字送语言模型；都没有 → 内置规则库文字匹配。
    网站文字始终送语言模型（配置时）。两条检测路径的发现去重后由模型综合总结。
    """
    now = db.now_ms()
    platform = (platform or "").strip() or fetch.platform_name_for(target) or "Amazon"
    market = (market or "").strip() or llm_rules.infer_market(target, platform)
    task_settings = settings if settings is not None else db.get_settings(owner_id)
    mode = scan_mode(task_settings)

    stages = _unified_stage_names(mode)
    page = {
        "id": db.uid("PROD"), "url": target, "name": target, "platform": platform,
        "status": "pending", "progress": 0, "stage": UNIFIED_PAGE_STAGES[0],
        "riskLevel": "none", "findingIds": [], "findingCount": 0,
        "data": {}, "ocr": [], "vision": [], "textReview": [],
        "channel": "page", "label": "页面源码审查",
    }
    products = [page]
    task = {
        "id": db.uid("SCAN"), "type": "unified", "source": "extension", "status": "running",
        "ownerId": owner_id, "createdAt": now, "startedAt": now, "finishedAt": None,
        "target": target, "platform": platform, "market": market, "keyword": None, "mode": mode,
        "currentStage": stages[0], "progress": 0,
        "stages": [{"name": n, "status": "pending", "startedAt": None, "finishedAt": None} for n in stages],
        "products": [p["id"] for p in products], "findings": [],
        "scannedProducts": 0, "pendingProducts": len(products), "failedProducts": 0,
        "completedProducts": 0, "findingsCount": 0,
        "coverage": None, "synthesis": None, "duplicatesRemoved": 0,
    }
    # 与图片任务同一把生命周期锁：任务一旦可被发现，停止/恢复/删除就必须看到它
    with _image_lifecycle_lock:
        try:
            if html:
                _pending_html[task["id"]] = html
            llm_rules.attach_to_task(task, task_settings, {
                "platform": platform, "target": target, "productName": product_name,
                "brand": brand, "description": description, "market": market,
                "language": _scan_language(task_settings),
            })
            _task_settings[task["id"]] = task_settings
            db.save_record(task, products, [])
            _launch(task["id"], _run_unified)
        except Exception:
            db.delete_record(task["id"])
            raise
    return task


def _unified_coverage(settings: dict, mode: str, page: dict,
                      finished: bool, extra_warnings: list[str]) -> dict:
    """合并页面文字与页面图片两条检测路径的覆盖声明；任一环节不完整则整体不完整。"""
    page_cov = review.coverage_statement(settings, bool(page.get("ocr")))
    checked = list(page_cov.get("checked") or [])
    gaps = list(page_cov.get("not_checked") or [])
    warnings_list = list(extra_warnings)
    complete = bool(finished)
    if mode in ("llm", "vision"):
        for entry in page.get("textReview") or []:
            name = entry.get("imageId") or "商品图片"
            if entry.get("status") == "completed":
                checked.append(f"{name}：图片 OCR 文字已送语言模型审查")
            elif entry.get("status") == "skipped":
                checked.append(f"{name}：{entry.get('message') or '已排除'}")
            else:
                warning = f"{name}：图片文字审查 — {entry.get('message', '未完成')}"
                gaps.append(warning)
                warnings_list.append(warning)
                complete = False
    if mode == "vision":
        vision_entries = page.get("vision") or []
        for entry in vision_entries:
            name = entry.get("imageId") or "商品图片"
            if entry.get("status") == "completed":
                checked.append(f"{name}：独立视觉审查已完成")
            elif entry.get("status") == "skipped":
                checked.append(f"{name}：{entry.get('message') or '已排除'}")
            else:
                warning = f"{name}：视觉审查 — {entry.get('message', '未完成')}"
                gaps.append(warning)
                warnings_list.append(warning)
                complete = False
        expected = len(page.get("data", {}).get("imageFiles") or [])
        if finished and expected and len(vision_entries) < expected:
            warnings_list.append("部分页面图片未完成视觉审查")
            complete = False
        if not expected:
            warnings_list.append("未从页面提取到商品图片，图片审查未执行")
    return {
        "path": "统一扫描：页面源码审查"
                + (" + 页面图片审查（OCR 文字 + 独立视觉）" if mode == "vision"
                   else " + 页面图片文字审查" if mode == "llm" else ""),
        "checked": checked, "not_checked": gaps, "complete": complete, "warnings": warnings_list,
    }


def _run_unified(task_id: str, stop: threading.Event) -> None:
    rec = db.get_record(task_id)
    if not rec or not rec["productList"]:
        return
    task = rec["task"]
    products = rec["productList"]
    page = products[0]
    settings = _settings_for(task_id, task)
    mode = task.get("mode") or scan_mode(settings)
    stage_names = [s["name"] for s in (task.get("stages") or [])]

    # 幂等重置：恢复/重跑时不残留上一次的发现与产物
    db.clear_findings(task_id)
    task.update(findings=[], findingsCount=0, error=None, synthesis=None, duplicatesRemoved=0,
                completedProducts=0, pendingProducts=len(products), failedProducts=0, scannedProducts=0)
    task["stages"] = [{"name": n, "status": "pending", "startedAt": None, "finishedAt": None} for n in stage_names]
    for p in products:
        p.update(findingIds=[], findingCount=0, riskLevel="none", status="pending", progress=0)
    page["ocr"] = []
    page["vision"] = []
    page["textReview"] = []

    page_findings: list[dict] = []
    image_findings: list[dict] = []
    merged: list[dict] = []
    warnings_list: list[str] = []
    finished = False

    def checkpoint() -> bool:
        task["coverage"] = _unified_coverage(settings, mode, page, finished,
                                             warnings_list + (["任务未完成，检测覆盖尚不完整"] if not finished else []))
        # 通道级覆盖声明落库：UI 与 HTML 报告分别展示
        page["coverage"] = task["coverage"]
        return db.save_unified_progress(task, products, merged, stop)

    def abort() -> None:
        task.update(status="stopped", finishedAt=db.now_ms(), currentStage=None)
        for s in task["stages"]:
            if s["status"] == "running":
                s["status"] = "pending"
        for p in products:
            if p["status"] == "scanning":
                p["status"] = "pending"
        checkpoint()

    if not checkpoint():
        return
    try:
        for i, name in enumerate(stage_names):
            if _stopped(stop):
                abort()
                return
            _set_stage(task, i, "running")
            page["stage"] = name
            page["progress"] = min(96, task["progress"])
            db.save_task(task)
            db.save_product(task_id, page)

            if name == "URL validation":
                page["url"] = fetch.validate_url(task["target"])
                page["name"] = page["url"]
            elif name == "Page discovery":
                supplied = _pending_html.pop(task_id, None)
                rec["_html"] = supplied if supplied else _fetch_page(page["url"], settings)
            elif name == "Product identification":
                extracted = fetch.extract_product(rec.get("_html", ""), page["url"])
                if not extracted["name"] or extracted["name"] == "Unknown product":
                    raise fetch.FetchError("Page does not look like a product page")
                rec["_extracted"] = extracted
            elif name == "Product information extraction":
                page["data"] = rec["_extracted"]
                page["name"] = rec["_extracted"]["name"]
            elif name == "Image extraction":
                rec["_images"] = []
                rec["_imageFiles"] = []
                seen: list[tuple[str, int]] = []
                duplicate_images = 0
                small_images = 0
                failed_images = 0
                excluded_urls = 0
                # 每页最多处理多少张（设置 → 扫描器 · 每次扫描最多图片数，默认 24）。
                # 不先截断链接：同一张图常被挂多个地址（缩略图/原图/webp+jpg），先按内容去重。
                limit = int((settings.get("scanner") or {}).get("maxImages") or 24)
                limit = max(1, min(limit, 40))
                url_patterns, _ = _exclude_rules(settings)
                candidates = rec["_extracted"].pop("imageUrls", []) or []
                secondary = rec["_extracted"].pop("secondaryImageUrls", []) or []
                page["data"]["secondaryImages"] = len(secondary)
                if not candidates and secondary:
                    # 页面结构识别不到商品图区域时才退回全页图片（可能含推荐位图）
                    candidates = secondary
                    page["data"]["imageSource"] = "fallback_all"
                page["data"]["imageUrls"] = []
                for url in candidates:
                    if len(rec["_images"]) >= limit:
                        break
                    low = url.lower()
                    if any(pattern in low for pattern in url_patterns):
                        # 平台自身的 UI/图标/脚本素材：下载前直接跳过
                        excluded_urls += 1
                        continue
                    blob = _download_image(url, settings)
                    if not blob:
                        failed_images += 1
                        continue
                    # 真实图片 + OCR 预过滤（剔除图标/小图，仅商品介绍图进入 OCR）
                    if not (ocr.is_image_bytes(blob) and ocr.passes_ocr_prefilter(blob)):
                        small_images += 1
                        continue
                    fingerprint = ocr.content_fingerprint(blob)
                    if ocr.is_duplicate(fingerprint, seen):
                        duplicate_images += 1
                        continue
                    if fingerprint:
                        seen.append(fingerprint)
                    fname = ocr.save_image(page["id"], len(rec["_images"]), blob)
                    rec["_images"].append(blob)
                    rec["_imageFiles"].append(fname)
                    page["data"]["imageUrls"].append(url)
                page["data"]["images"] = len(rec["_images"])
                page["data"]["imageFiles"] = rec["_imageFiles"]
                page["data"]["candidateImages"] = len(candidates)
                page["data"]["imageLimit"] = limit
                if duplicate_images:
                    # 报告里说明去重过，避免“图片数量比页面少”看起来像漏抓
                    page["data"]["duplicateImages"] = duplicate_images
                if excluded_urls:
                    page["data"]["excludedUrlImages"] = excluded_urls
                logging.getLogger("engine").info(
                    "image extraction: candidates=%d secondary=%d kept=%d duplicate=%d small_or_invalid=%d "
                    "download_failed=%d excluded_url=%d limit=%d",
                    len(candidates), len(secondary), len(rec["_images"]), duplicate_images,
                    small_images, failed_images, excluded_urls, limit,
                )
            elif name == "OCR processing":
                # 仅保留识别到文字的块（无文字的样式图不进结果）；imageId 与 _images 顺序对齐；
                # 入库补 status=completed：ocr_image 原始结果不带状态字段，报告会显示「状态未知」
                ocr_all: dict[str, dict] = {}
                for idx, blob in enumerate(rec.get("_images", [])):
                    image_id = f"IMG-{idx + 1}"
                    result = ocr.ocr_image(blob, image_id, settings)
                    if result:
                        ocr_all[image_id] = result
                page["ocr"] = [
                    {**result, "status": "completed"}
                    for image_id, result in ocr_all.items() if result.get("text")
                ]
                # OCR 之后按关键词排除标准标签（能效标识等）：图片仍留在证据里，只是不送模型审查
                _, text_keywords = _exclude_rules(settings)
                image_urls = page["data"].get("imageUrls") or []
                excluded: list[dict] = []
                for idx in range(len(rec.get("_images", []))):
                    image_id = f"IMG-{idx + 1}"
                    text = (ocr_all.get(image_id) or {}).get("text") or ""
                    url = image_urls[idx] if idx < len(image_urls) else ""
                    hit = next((kw for kw in text_keywords
                                if kw.lower() in text.lower() or kw.lower() in url.lower()), "")
                    if hit:
                        excluded.append({"imageId": image_id, "reason": f"匹配排除关键词“{hit}”"})
                if excluded:
                    page["data"]["excludedImages"] = excluded
            elif name == "Image text analysis":
                # OCR 图片文字送语言模型（未配置语言模型时如实记录 not_configured）。
                # page["ocr"] 只含识别到文字的块（无文字图片在 OCR processing 已过滤）。
                excluded_reasons = {e["imageId"]: e["reason"]
                                    for e in page["data"].get("excludedImages") or []}
                for result in page.get("ocr") or []:
                    if _stopped(stop):
                        abort()
                        return
                    if result["imageId"] in excluded_reasons:
                        page["textReview"].append({
                            "imageId": result["imageId"], "status": "skipped",
                            "message": "已排除：" + excluded_reasons[result["imageId"]],
                        })
                        continue
                    extra, state = image_review.model_review(None, result["imageId"], page, result["text"],
                                                             task["platform"], settings, "llm", lambda: db.uid("FND"))
                    page["textReview"].append(state)
                    image_findings = image_review.dedupe(image_findings + extra)
                    merged = page_findings + image_findings
                    if not checkpoint():
                        return
            elif name == "Image visual analysis":
                # 所有提取到的图片送视觉模型（带 OCR 文字作上下文），排除项不送审
                ocr_by_id = {r["imageId"]: r for r in page.get("ocr") or []}
                excluded_reasons = {e["imageId"]: e["reason"]
                                    for e in page["data"].get("excludedImages") or []}
                for idx, blob in enumerate(rec.get("_images", [])):
                    if _stopped(stop):
                        abort()
                        return
                    image_id = f"IMG-{idx + 1}"
                    if image_id in excluded_reasons:
                        page["vision"].append({
                            "imageId": image_id, "status": "skipped",
                            "message": "已排除：" + excluded_reasons[image_id],
                        })
                        continue
                    text = (ocr_by_id.get(image_id) or {}).get("text") or ""
                    extra, state = image_review.model_review(blob, image_id, page, text,
                                                             task["platform"], settings, "vision", lambda: db.uid("FND"))
                    page["vision"].append(state)
                    image_findings = image_review.dedupe(image_findings + extra)
                    merged = page_findings + image_findings
                    if not checkpoint():
                        return
            elif name == "Page content analysis":
                page_findings = review.review_product(page, task.get("platform") or "Amazon", settings,
                                                      lambda: db.uid("FND"))
                page["rewrite"] = rewrite.build_rewrite(page["data"], page_findings,
                                                        task.get("platform") or "Amazon", settings)
                merged = page_findings + image_findings
                db.add_findings(task_id, merged)
            elif name == "Cross-source deduplication":
                merged, removed = synthesis.dedupe(page_findings + image_findings)
                task["duplicatesRemoved"] = removed
                db.clear_findings(task_id)
                db.add_findings(task_id, merged)
            elif name == "AI synthesis":
                task["synthesis"] = synthesis.summarize(task, products, merged, settings)
                if task["synthesis"].get("status") == "failed":
                    warnings_list.append(task["synthesis"].get("message") or "AI 综合总结不可用")
            elif name == "Report generation":
                pass  # HTML 报告在 GET /api/reports/{id}/html 按需渲染

            _set_stage(task, i, "completed")
            if not checkpoint():
                return
            if _pause(stop):
                abort()
                return

        finished = True
        task.update(status="completed", finishedAt=db.now_ms(), progress=100, currentStage=None,
                    completedProducts=len(products), pendingProducts=0, scannedProducts=len(products))
        for p in products:
            p.update(status="completed", progress=100, stage="Complete",
                     findingIds=[f["id"] for f in merged if f.get("productId") == p["id"]],
                     findingCount=len([f for f in merged if f.get("productId") == p["id"]]),
                     riskLevel=review.risk_of([f for f in merged if f.get("productId") == p["id"]]))
        task["findings"] = [f["id"] for f in merged]
        task["findingsCount"] = len(merged)
        checkpoint()
    except Exception:  # noqa: BLE001 — 任务失败要可见，且不得据此判定通过
        logging.getLogger("engine").exception("unified scan failed: %s", task_id)
        task.update(status="failed", finishedAt=db.now_ms(), error="Unified scan failed; review incomplete",
                    failedProducts=1, pendingProducts=0)
        for s in task["stages"]:
            if s["status"] == "running":
                s["status"] = "failed"
        for p in products:
            if p["status"] == "scanning":
                p["status"] = "failed"
        checkpoint()


# ---------------------------------------------------------------- 生命周期

def _launch(task_id: str, runner) -> None:
    stop = threading.Event()

    def _run() -> None:
        try:
            runner(task_id, stop)
        finally:
            # 线程结束后从注册表移除，避免 _threads/_stops 随任务数无限增长
            with _lock:
                if _threads.get(task_id) is threading.current_thread():
                    _threads.pop(task_id, None)
                    _stops.pop(task_id, None)

    thread = threading.Thread(target=_run, daemon=True, name=f"scan-{task_id}")
    with _lock:
        _stops[task_id] = stop
        _threads[task_id] = thread
    thread.start()


def halt(task_id: str, timeout: float = 8.0) -> None:
    """发停止信号并等待任务线程退出（删除任务前调用，防止线程复活已删数据）。"""
    rec = db.get_record(task_id)
    if rec and rec["task"].get("type") == "images":
        stop_images(task_id)
        return  # 无需等待远程调用：受守卫的写入无法复活该任务
    _pending_html.pop(task_id, None)
    _task_settings.pop(task_id, None)
    with _lock:
        event = _stops.get(task_id)
        thread = _threads.get(task_id)
    if event:
        event.set()
    if thread and thread.is_alive():
        thread.join(timeout)


def stop_images(task_id: str) -> dict | None:
    with _image_lifecycle_lock:
        with _lock:
            event = _stops.get(task_id)
        return db.stop_image_task(task_id, event)


def delete_images(task_id: str) -> bool:
    """删除与图片任务的停止/恢复串行化，而不是与远程调用串行化。"""
    import shutil
    from .config import IMAGES_DIR

    with _image_lifecycle_lock:
        rec = db.get_record(task_id)
        if not rec:
            return False
        stop_images(task_id)
        db.delete_record(task_id)
        for product in rec["productList"]:
            shutil.rmtree(IMAGES_DIR / product["id"], ignore_errors=True)
        return True


def resume_images(task_id: str) -> dict | None:
    with _image_lifecycle_lock:
        rec = db.get_record(task_id)
        if not rec:
            return None
        task = rec["task"]
        if task["status"] != "stopped":
            return task
        # 旧的模型调用可能还在收尾；它自己的停止事件会拦下它的全部写入，
        # 即使新线程已把任务重新置为 running
        task.update(status="running", finishedAt=None, error=None)
        db.save_task(task)
        _launch(task_id, _run_images)
        return task


def stop(task_id: str) -> dict | None:
    rec = db.get_record(task_id)
    if not rec:
        return None
    if rec["task"].get("type") in ("images", "unified"):
        # 统一扫描与图片任务同一把生命周期锁、同一个停止落库路径：
        # 只 set 停止事件不落库的话，runner 的 abort→checkpoint 会被
        # save_unified_progress 的守卫（停止信号下拒绝写回）挡掉，stopped 永不落库。
        return stop_images(task_id)
    with _lock:
        event = _stops.get(task_id)
    if event:
        event.set()
    else:
        # 没有存活线程（如服务重启后）：直接落库为 stopped
        task = rec["task"]
        if task["status"] == "running":
            task["status"] = "stopped"
            task["finishedAt"] = db.now_ms()
            for p in rec["productList"]:
                if p["status"] == "scanning":
                    p["status"] = "pending"
                    db.save_product(task_id, p)
            db.save_task(task)
    return db.get_record(task_id)["task"]


def resume(task_id: str, settings: dict | None = None) -> dict | None:
    rec = db.get_record(task_id)
    if not rec:
        return None
    task = rec["task"]
    if task.get("type") == "images":
        if settings is not None:
            _task_settings[task_id] = settings
        return resume_images(task_id)
    if task["status"] != "stopped":
        return task
    if settings is not None:
        _task_settings[task_id] = settings
    task["status"] = "running"
    task["finishedAt"] = None
    if task["type"] in ("exact", "unified"):
        for s in task["stages"] or []:
            if s["status"] == "failed":
                s["status"] = "pending"
        db.save_task(task)
        _launch(task_id, _run_exact if task["type"] == "exact" else _run_unified)
    else:
        db.save_task(task)
        _launch(task_id, _run_search)
    return task


def mark_interrupted() -> int:
    """服务启动时调用：上次进程遗留的 running 任务标记为 stopped（可 resume）。"""
    count = 0
    for rec in db.list_records():
        task = rec["task"]
        if task["status"] == "running":
            task["status"] = "stopped"
            task["finishedAt"] = db.now_ms()
            task["error"] = "Interrupted: service restarted"
            for p in rec["productList"]:
                if p["status"] == "scanning":
                    p["status"] = "pending"
                    db.save_product(task["id"], p)
            db.save_task(task)
            count += 1
    return count
