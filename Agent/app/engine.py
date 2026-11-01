"""后台扫描引擎：exact / search / images / unified 流水线，支持 stop / resume 与并发控制。"""
from __future__ import annotations

import threading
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

_STAGE_PAUSE = 0.45  # 每个阶段之间的节拍，便于 UI 观察进度


def _new_stages() -> list[dict]:
    return [{"name": n, "status": "pending", "startedAt": None, "finishedAt": None} for n in EXACT_STAGES]


def _stopped(stop: threading.Event) -> bool:
    return stop.is_set()


def _pause(stop: threading.Event, seconds: float = _STAGE_PAUSE) -> bool:
    """节拍等待；期间收到停止信号返回 True。"""
    return stop.wait(seconds)


# ---------------------------------------------------------------- exact

def create_exact(target: str, html: str | None = None, source: str = "url",
                 owner_id: str | None = None, settings: dict | None = None) -> dict:
    """创建精确扫描。html 非空时跳过抓取（浏览器扩展直供页面源码）。"""
    now = db.now_ms()
    # 按 URL 推断平台（扩展直供页面/直接贴商品链接时，报告与审查都要显示真实平台而非 fallback Amazon）
    platform = fetch.platform_name_for(target)
    task = {
        "id": db.uid("SCAN"), "type": "exact", "status": "running",
        "createdAt": now, "startedAt": now, "finishedAt": None,
        "target": target, "platform": platform, "keyword": None,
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
        "platform": platform, "target": target,
        "productName": product.get("name", ""), "keyword": None,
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
                    html = fetch.fetch_page(product["url"], timeout=settings["scanner"]["timeout"] / 1000)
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
                    blob = fetch.download_image(url)
                    # 真实图片 + OCR 预过滤（剔除图标/小图，仅商品介绍图进入 OCR）
                    if blob and ocr.is_image_bytes(blob) and ocr.passes_ocr_prefilter(blob):
                        fname = ocr.save_image(product["id"], len(rec["_images"]), blob)
                        rec["_images"].append(blob)
                        rec["_imageFiles"].append(fname)
                product["data"]["images"] = len(rec["_images"])
                product["data"]["imageFiles"] = rec["_imageFiles"]
            elif name == "OCR processing":
                # 仅保留识别到文字的块（无文字的样式图不进结果）
                product["ocr"] = [
                    r for idx, blob in enumerate(rec.get("_images", []))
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
                  owner_id: str | None = None, settings: dict | None = None) -> dict:
    now = db.now_ms()
    task = {
        "id": db.uid("SCAN"), "type": "search", "status": "running",
        "createdAt": now, "startedAt": now, "finishedAt": None,
        "target": None, "platform": platform, "keyword": keyword,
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
    llm_rules.attach_to_task(task, task_settings, {"platform": platform, "keyword": keyword})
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
            html = fetch.fetch_page(product["url"], timeout=settings["scanner"]["timeout"] / 1000)
            if advance(25, 1):
                return
            extracted = fetch.extract_product(html, product["url"])
            if advance(45, 3):
                return
            image_blobs = []
            image_files = []
            for url in extracted.pop("imageUrls", [])[:6]:
                blob = fetch.download_image(url)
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

        product["ocr"] = [
            r for idx, blob in enumerate(image_blobs)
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
                  owner_id: str | None = None, settings: dict | None = None) -> dict:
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
        "platform": platform, "keyword": None, "currentStage": IMAGE_STAGES[0], "progress": 0,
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
UNIFIED_SHOT_STAGES = ["Screenshot OCR processing", "Screenshot text analysis", "Screenshot visual analysis"]
UNIFIED_TAIL_STAGES = ["Cross-source deduplication", "AI synthesis", "Report generation"]


def _unified_stage_names(vision: bool) -> list[str]:
    return UNIFIED_PAGE_STAGES + (UNIFIED_SHOT_STAGES if vision else []) + UNIFIED_TAIL_STAGES


def scan_mode(settings: dict) -> str:
    """按用户已配置的模型决定扫描方式：vision（含截图审查）/ llm（等价页面直送）/ rules（纯文字匹配）。"""
    if image_review.configured(settings, "vision"):
        return "vision"
    if llm.llm_configured(settings):
        return "llm"
    return "rules"


def create_unified(target: str, html: str | None = None, blobs: list[bytes] | None = None,
                   product_name: str = "", brand: str = "", description: str = "",
                   platform: str = "", owner_id: str | None = None, settings: dict | None = None) -> dict:
    """统一扫描：页面源码审查（始终执行）+ 截图审查（配置了视觉模型时）。

    两条通道的发现合并为同一个任务，去重后由模型做一次综合总结。
    """
    import shutil
    from .config import IMAGES_DIR

    now = db.now_ms()
    platform = (platform or "").strip() or fetch.platform_name_for(target) or "Amazon"
    task_settings = settings if settings is not None else db.get_settings(owner_id)
    mode = scan_mode(task_settings)
    # 只有配置了视觉模型才做截图审查；其余模式即使收到截图也不消费，避免重复计费与误报。
    shots = list(blobs or []) if mode == "vision" else []

    stages = _unified_stage_names(mode == "vision")
    page = {
        "id": db.uid("PROD"), "url": target, "name": target, "platform": platform,
        "status": "pending", "progress": 0, "stage": UNIFIED_PAGE_STAGES[0],
        "riskLevel": "none", "findingIds": [], "findingCount": 0,
        "data": {}, "ocr": [], "channel": "page", "label": "页面源码审查",
    }
    shot = None
    if mode == "vision":
        shot = {
            "id": db.uid("PROD"), "url": "", "name": product_name or "截图审查",
            "platform": platform, "status": "pending", "progress": 0, "stage": "Pending",
            "riskLevel": "none", "findingIds": [], "findingCount": 0,
            "ocr": [], "vision": [], "textReview": [], "channel": "screenshot", "label": "截图审查",
            "data": {"name": product_name, "brand": brand, "description": description,
                     "bullets": [], "images": len(shots), "imageFiles": []},
        }
    products = [page] + ([shot] if shot else [])
    task = {
        "id": db.uid("SCAN"), "type": "unified", "source": "extension", "status": "running",
        "ownerId": owner_id, "createdAt": now, "startedAt": now, "finishedAt": None,
        "target": target, "platform": platform, "keyword": None, "mode": mode,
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
            if shot and shots:
                shot["data"]["imageFiles"] = [ocr.save_image(shot["id"], i, blob) for i, blob in enumerate(shots)]
            llm_rules.attach_to_task(task, task_settings, {
                "platform": platform, "target": target, "productName": product_name,
                "brand": brand, "description": description,
            })
            _task_settings[task["id"]] = task_settings
            db.save_record(task, products, [])
            _launch(task["id"], _run_unified)
        except Exception:
            if shot:
                shutil.rmtree(IMAGES_DIR / shot["id"], ignore_errors=True)
            db.delete_record(task["id"])
            raise
    return task


def _unified_coverage(settings: dict, mode: str, page: dict, shot: dict | None,
                      finished: bool, extra_warnings: list[str]) -> dict:
    """合并两条通道的检测覆盖声明；任一侧不完整则整体不完整。"""
    page_cov = review.coverage_statement(settings, bool(page.get("ocr")))
    checked = list(page_cov.get("checked") or [])
    gaps = list(page_cov.get("not_checked") or [])
    warnings_list = list(extra_warnings)
    complete = bool(finished)
    if mode == "vision" and shot is not None:
        shot_cov = image_review.coverage(shot, rules_done=True, finished=finished)
        for item in shot_cov.get("checked") or []:
            if item not in checked:
                checked.append(item)
        for item in shot_cov.get("not_checked") or []:
            if item not in gaps:
                gaps.append(item)
        warnings_list.extend(shot_cov.get("warnings") or [])
        complete = complete and bool(shot_cov.get("complete"))
        if not shot.get("data", {}).get("imageFiles"):
            warnings_list.append("配置了视觉模型但未收到截图，截图审查未执行")
    return {
        "path": "统一扫描：" + ("页面源码审查 + 截图审查" if mode == "vision" else "页面源码审查"),
        "checked": checked, "not_checked": gaps, "complete": complete, "warnings": warnings_list,
    }


def _run_unified(task_id: str, stop: threading.Event) -> None:
    from .config import IMAGES_DIR

    rec = db.get_record(task_id)
    if not rec or not rec["productList"]:
        return
    task = rec["task"]
    products = rec["productList"]
    page = next((p for p in products if p.get("channel") == "page"), products[0])
    shot = next((p for p in products if p.get("channel") == "screenshot"), None)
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
    if shot is not None:
        shot.update(ocr=[], vision=[], textReview=[])

    page_findings: list[dict] = []
    shot_findings: list[dict] = []
    merged: list[dict] = []
    warnings_list: list[str] = []
    finished = False

    def checkpoint() -> bool:
        task["coverage"] = _unified_coverage(settings, mode, page, shot, finished,
                                             warnings_list + (["任务未完成，检测覆盖尚不完整"] if not finished else []))
        # 各通道自己的覆盖声明落库：UI 与 HTML 报告按「两部分并列」分别展示
        page["coverage"] = review.coverage_statement(settings, bool(page.get("ocr")))
        if shot is not None:
            shot["coverage"] = image_review.coverage(shot, rules_done=True, finished=finished)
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
            page["stage"] = name if name in UNIFIED_PAGE_STAGES else page["stage"]
            page["progress"] = min(96, task["progress"])
            db.save_task(task)
            db.save_product(task_id, page)

            if name == "URL validation":
                page["url"] = fetch.validate_url(task["target"])
                page["name"] = page["url"]
            elif name == "Page discovery":
                supplied = _pending_html.pop(task_id, None)
                rec["_html"] = supplied if supplied else fetch.fetch_page(
                    page["url"], timeout=settings["scanner"]["timeout"] / 1000)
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
                for url in rec["_extracted"].pop("imageUrls", [])[:12]:
                    blob = fetch.download_image(url)
                    if blob and ocr.is_image_bytes(blob) and ocr.passes_ocr_prefilter(blob):
                        fname = ocr.save_image(page["id"], len(rec["_images"]), blob)
                        rec["_images"].append(blob)
                        rec["_imageFiles"].append(fname)
                page["data"]["images"] = len(rec["_images"])
                page["data"]["imageFiles"] = rec["_imageFiles"]
            elif name == "OCR processing":
                page["ocr"] = [
                    r for idx, blob in enumerate(rec.get("_images", []))
                    if (r := ocr.ocr_image(blob, f"IMG-{idx + 1}", settings)) and r["text"]
                ]
            elif name == "Page content analysis":
                page_findings = review.review_product(page, task.get("platform") or "Amazon", settings,
                                                      lambda: db.uid("FND"))
                page["rewrite"] = rewrite.build_rewrite(page["data"], page_findings,
                                                        task.get("platform") or "Amazon", settings)
                merged = list(page_findings)
                db.add_findings(task_id, merged)
            elif name == "Screenshot OCR processing":
                for index, filename in enumerate(shot["data"]["imageFiles"]):
                    if _stopped(stop):
                        abort()
                        return
                    blob = (IMAGES_DIR / shot["id"] / filename).read_bytes()
                    shot["ocr"].append(image_review.run_ocr(blob, f"IMG-{index + 1}", settings))
                    merged = page_findings + shot_findings
                    if not checkpoint():
                        return
            elif name == "Screenshot text analysis":
                shot_findings = image_review.rule_review(shot, task["platform"] or "Amazon", lambda: db.uid("FND"))
                for index, result in enumerate(shot["ocr"]):
                    if _stopped(stop):
                        abort()
                        return
                    if result["status"] != "completed":
                        state = {"imageId": result["imageId"], "status": "failed", "message": "OCR text unavailable"}
                        extra = []
                    elif not result["text"].strip():
                        state = {"imageId": result["imageId"], "status": "not_needed", "message": "No OCR text detected"}
                        extra = []
                    else:
                        extra, state = image_review.model_review(None, result["imageId"], shot, result["text"],
                                                                 task["platform"], settings, "llm", lambda: db.uid("FND"))
                    shot["textReview"].append(state)
                    shot_findings = image_review.dedupe(shot_findings + extra)
                    merged = page_findings + shot_findings
                    if not checkpoint():
                        return
                if shot["data"].get("name") or shot["data"].get("description"):
                    extra, state = image_review.model_review(None, None, shot, "", task["platform"],
                                                             settings, "llm", lambda: db.uid("FND"))
                    shot["textReview"].append(state)
                    shot_findings = image_review.dedupe(shot_findings + extra)
            elif name == "Screenshot visual analysis":
                for index, filename in enumerate(shot["data"]["imageFiles"]):
                    if _stopped(stop):
                        abort()
                        return
                    blob = (IMAGES_DIR / shot["id"] / filename).read_bytes()
                    text = shot["ocr"][index]["text"] if index < len(shot["ocr"]) else ""
                    extra, state = image_review.model_review(blob, f"IMG-{index + 1}", shot, text,
                                                             task["platform"], settings, "vision", lambda: db.uid("FND"))
                    shot["vision"].append(state)
                    shot_findings = image_review.dedupe(shot_findings + extra)
                    merged = page_findings + shot_findings
                    if not checkpoint():
                        return
            elif name == "Cross-source deduplication":
                merged, removed = synthesis.dedupe(page_findings + shot_findings)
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
    if rec["task"].get("type") == "images":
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
