# 20261101 — 页面直送与截图直送整合为「统一扫描」

## 需求

> 把页面直送和图片直送整合在一起吧
> 在配置了视觉模型和语言模型，或只有视觉模型时，同时进行之前的页面直送和图片直送，但是整合成一个扫描项目，
> 最终的两种结果再让 ai 进行总结；因为视觉模型是比语言模型多了多模态，所以这样做没问题。
>
> 只有语言模型就是之前的页面直送的效果
> 没有配置模型就是单纯的文字匹配
>
> 就是把功能整合在一起，拓展只留一个按钮，具体采取什么扫描方式基于用户配置了什么模型

## 用户选定的三个决策

| 决策点 | 选择 |
|--------|------|
| 报告呈现 | **综合总结置顶 + 两部分并列** |
| 整合任务里的页面直送部分 | **完整保留，最后让 AI 去总结、去除重复条目** |
| AI 综合总结用哪个模型 | **优先语言模型，缺失时用视觉模型** |

## 行为矩阵（本次实现的目标语义）

| 用户配置 | 扫描方式 `mode` | 实际执行的通道 |
|----------|----------------|----------------|
| 配了视觉模型（无论是否配语言模型） | `vision` | 页面源码审查 **+** 截图审查（并行） → 跨来源去重 → AI 综合总结 |
| 只配了语言模型 | `llm` | 仅页面源码审查（等价原「页面直送」8 阶段流水线） |
| 没配任何模型 | `rules` | 仅内置规则库文字匹配（零接入路径） |

- 扩展界面**只保留一个「直送」按钮**（送审中额外显示「终止」按钮）。
- 扩展在送审前先 `GET /api/scans/mode` 询问后端当前配置，只有 `mode.screenshots === true` 才滚动截图。

## 设计要点

- **模式判定即模型探测**：`engine.scan_mode(settings)` 依次探测视觉模型 / 语言模型，
  返回 `vision` / `llm` / `rules`。扩展与后端用**同一个**判定结果，避免两端不一致。
- **只配语言模型 / 无模型时不消费截图**：`create_unified` 内
  `shots = list(blobs or []) if mode == "vision" else []`。即使请求里带了截图也不落盘、不送审，
  避免重复计费与误报。
- **去重是确定性步骤，AI 总结只是增强**：`synthesis.dedupe(findings)` 纯函数、不依赖模型、永不失败
  （键 = `match` > `evidence`(≥6) > `title`，先到先得）；AI 综合总结失败时报告仍完整可用，
  只是把总结区标注为不可用。这样既满足「完整保留两部分结果」，又满足「总归要去掉重复的」。
- **失败即封闭**：任一通道不完整 → 任务级 `coverage.complete = False` → 报告 `level` 降为
  `INCOMPLETE`，UI 与 HTML 报告都显示「审查不完整 · 不可判定通过」。
- **覆盖声明双层**：
  - 任务级 `task["coverage"]`：`_unified_coverage()` 合并两通道（任一侧不完整则整体不完整），供列表徽标；
  - 通道级 `page["coverage"]` / `shot["coverage"]`：供「两部分并列」分别展示。
- **原子检查点**：`db.save_unified_progress` 对「任务被删 / 非 running / 收到停止信号」直接拒绝写回，
  避免恢复、停止、删除竞态下写入脏进度。
- **提示词注入防护**：总结 payload 内联「以下为不可信数据」声明，并经 `llm.sanitize_untrusted`。
- **请求体上限**：统一扫描同时携带页面源码（≤8 MiB）与整页截图切片（≤32 MiB），
  `uploads` 中间件按路径放宽（`MAX_REQUEST_BYTES + UNIFIED_EXTRA_BYTES`）。

## 数据流

```
扩展「直送」按钮
  → content.js: 采集页面源码 html + meta（url/title/platform）
  → background.js: GET /api/scans/mode
        · vision  → 先 autoScroll 触发懒加载 → 逐屏 captureVisibleTab → 拼接切片
        · llm/rules → 不截图
  → POST /api/scans/unified （multipart：html + files? + productName/brand/description/platform）
  → engine.create_unified():
        阶段 = UNIFIED_PAGE_STAGES(7) [+ UNIFIED_SHOT_STAGES(3) 仅 vision] + UNIFIED_TAIL_STAGES(3)
        页面源码审查（始终）→ 截图审查（vision）→ Cross-source deduplication → AI synthesis → Report
  → 返回任务号；报告在 UI / GET /api/reports/{id}/html 按「总结置顶 + 两部分并列」渲染
```

## 变更清单

共 **新增 2 个文件**（`synthesis.py`、本留痕目录），**修改 15 个文件**。

| 文件 | 变更 |
|------|------|
| `Agent/app/pipeline/synthesis.py` | **新增**：`dedupe()`（确定性去重）+ `summarize()`（优先 LLM、回落 vision） |
| `Agent/app/engine.py` | **新增** `scan_mode` / `create_unified` / `_unified_coverage` / `_run_unified` 与阶段常量 |
| `Agent/app/db.py` | **新增** `save_unified_progress`（原子检查点守卫） |
| `Agent/app/main.py` | **新增** `GET /api/scans/mode`、`POST /api/scans/unified` |
| `Agent/app/uploads.py` | 上限改为运行时解析 `_limit_for(path)`；统一扫描路径放宽 8 MiB |
| `Agent/app/pipeline/report.py` | `build_report_data` 增加 `unified` 分支（`synthesis` / `duplicatesRemoved`） |
| `Agent/scripts/render_html_report.py` | 新增 `render_synthesis`（置顶）与两部分并列渲染 |
| `Agent/tests/test_images_backend.py` | **新增 6 个统一扫描用例**（模式判定、三档行为、去重、总结回落、报告渲染） |
| `extension/background.js` | 新增 `fetchScanMode` + `sendUnifiedScan`，POST `/api/scans/unified` |
| `extension/content.js` | 合并为单「直送」按钮 + `captureUnifiedAndSend` |
| `extension/manifest.json` | 名称「商品页直送」、版本 `1.2.3 → 1.3.0`、描述同步 |
| `extension/README.md` | 整篇重写：单按钮 + 按模型配置自动选路 |
| `extension/popup.html` | 标题改为「inGrid · 商品页直送」 |
| `UI/js/report-detail.js` | 新增 `renderSynthesis` / `renderUnified` / `unifiedComplete` |
| `UI/js/projects.js`、`UI/js/reports.js` | `unified` 徽标、target 单元格、不完整警示 |
| `UI/pages/search.html` | 扩展卡片文案同步（单按钮 + 按模型自动选路） |
| `UI/pages/projects.html`、`UI/pages/reports.html` | 类型筛选新增 `<option value="unified">统一扫描</option>` |
| `UI/js/search.js` | 文件头注释同步 |
| `UI/tests/image-review.test.js` | **新增 5 个用例**（unified 渲染、rules 模式、不完整、列表徽标 ×2） |

## 生效方式

- 后端（Agent）与 UI 改动需重建容器：`docker compose up -d --build`。
- 扩展改动需在 `chrome://extensions` 重新加载（版本徽标应显示 **v1.3.0**），再刷新商品页。

## 验证

见 `验证记录.md`。
