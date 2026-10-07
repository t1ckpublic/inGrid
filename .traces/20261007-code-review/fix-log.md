# 代码排查修复留痕（2026-10-07）

背景：Improvement.md 清空为模板后，转入主动代码审查。通读后端全部文件（engine/db/main/llm/ocr/rules/rag/report/rewrite/demo/discover/fetch/config），只修确定性 bug，不做风格重构。

## 修复清单

1. **watcher 线程泄漏**（engine.py `_run_search`）：进度线程循环条件 `while not stop.wait(0.5)`，任务正常完成时 stop 永不 set，每个搜索扫描遗留一个每 0.5s 刷 SQLite 的永久线程。修：独立 `done` Event + `try/finally` + `watcher.join(timeout=1.5)`，删除 `stop.wait(0.6)` 收尾 hack。
2. **exact 商品 ID 碰撞**（engine.py `create_exact`）：`PROD-{毫秒%9000}` 无任务后缀，products.id 是全局主键，并行任务同毫秒互覆。改 `db.uid("PROD")`（uuid 5 位，全局唯一）。搜索发现的 `PROD-{1000+i}-{task[-4:]}` 与 demo 的 `PROD-{2000+i}-...` 同样统一为 uid（后缀 4 hex 仅 1/65536 防碰撞）。
3. **线程注册表泄漏**（engine.py `_launch`）：`_threads/_stops` 条目永不清理。修：包装 runner，finally 中 pop。顺带新增 `halt(task_id)`（set stop + join），供删除端点使用。
4. **LLM 429/5xx 不重试**（llm.py `chat`）：重试只捕获网络异常，`raise_for_status()` 的 429 限流/5xx 直接失败。修：429/5xx 纳入重试，其余 4xx 立即抛出。
5. **删除运行中任务复活孤儿数据**（main.py delete 端点）：删除不停止后台线程，线程继续 `save_product` 把已删 products 写回。修：delete 前 `engine.halt()` 等待线程退出；同时清理 `IMAGES_DIR/<product_id>` 落盘图片（原先删除只清数据库，磁盘泄漏）。scans/reports 两个 delete 端点合并为 `_delete_task`。
6. **OCR 引擎并发重复初始化**（ocr.py `_get_engine`）：多 worker 首次并发加载 RapidOCR 模型会重复初始化。加双检锁。
7. **rules.py 死代码**：删除从未使用的 `head = ...` 行。

## 验证（Docker 全栈，localhost:8080）

- 健康检查 ok，OCR 就绪，知识库 102 chunks。
- exact 扫描 demo 页：completed，78 findings（High 50 / Medium 28），商品 ID 为 `PROD-1C5EF`（uid 格式生效），2 图 2 OCR 块。
- search 扫描 Amazon 真实平台搜索（channel: platform-search）：completed。
- 删除运行中任务：6 秒后仍 404，无复活。
- 线程泄漏：anyio 池预热至 108 后，跑 2 个搜索任务并等待完成，线程数回落至基线 91（旧代码每个搜索任务会 +1 永久泄漏）。
- 测试残留任务已通过 DELETE API 清理。

改动文件：Agent/app/{engine.py, main.py}、Agent/app/pipeline/{llm.py, ocr.py, rules.py}。未 commit。
