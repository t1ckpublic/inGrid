# 20261101 — 取消滚动截图，统一扫描改为「页面源码直送 + 页面图片审查」

## 需求

> 取消滚动截图，但保留滚动加载网页
> 加载网页后直送网页代码回后端，像是之前的页面直送
> 但对其中的图片有如下流程：
>
> 1. 有视觉模型
> 所有提取到的图片送视觉模型 + OCR 提取图片文字送语言模型双重检测
> 网站文字送语言模型
>
> 2. 没有视觉模型
> OCR 提取图片文字送语言模型
> 网站文字送语言模型

## 行为矩阵（本次实现的目标语义）

| 用户配置 | 扫描方式 `mode` | 实际执行的审查 |
|----------|----------------|----------------|
| 配了视觉模型（无论是否配语言模型） | `vision` | 页面源码审查（网站文字：内置规则 + LLM/RAG）**+** 页面图片审查：每张提取到的图片送视觉模型独立审查画面 **且** OCR 图片文字送语言模型（双重检测） → 跨来源去重 → AI 综合总结 |
| 只配了语言模型 | `llm` | 页面源码审查 **+** 页面图片文字审查（OCR 图片文字送语言模型） |
| 没配任何模型 | `rules` | 仅页面源码内置规则库文字匹配（不安排图片审查阶段） |

- 扩展**保留滚动加载**（autoScroll 触发懒加载），但**不再截屏、不再上传任何图片文件**；
  送达后端的只有滚动加载后的页面源码。
- 页面图片由**后端从页面源码提取**（复用 `fetch.extract_product` 的 imageUrls 提取与
  `download_image` 下载，OCR 预筛尺寸下限照常生效）。
- 阶段数：`rules` 10 阶段（7 页面 + 3 收尾）、`llm` 11 阶段（+Image text analysis）、
  `vision` 12 阶段（+Image text/visual analysis）。

## 设计要点

- **截图通道（shot product）整体移除**：统一扫描回归单 page product，页面图片审查直接挂在
  page product 上（新增 `vision` / `textReview` 字段）。图片本就由页面 HTML 提取并落在
  page 名下的图片目录，挂同一 product 语义最自然，报告渲染可直接复用逐图证据组件。
- **图片审查复用 `image_review.model_review`**：
  - `Image text analysis`（llm / vision 模式）：对每条含文字的 OCR 结果，
    `model_review(None, imageId, page, text, …, "llm", …)`——OCR 文字送语言模型；
    未配置语言模型时如实记录 `not_configured`（例如只配视觉模型时）并计入覆盖缺口。
  - `Image visual analysis`（仅 vision 模式）：对每张提取到的图片，
    `model_review(blob, imageId, page, ocrText, …, "vision", …)`——图片画面送视觉模型，
    OCR 文字作为上下文一并提供。
- **OCR 与 imageId 对齐**：`OCR processing` 过滤无文字块后稀疏保留 `IMG-{idx+1}`，
  与 `rec["_images"]` 索引严格对齐；视觉阶段用 `ocr_by_id` 取同图 OCR 文字作上下文。
- **去重顺序保持页面优先**：`synthesis.dedupe(page_findings + image_findings)`，
  页面文字发现先到先得；图片通道重复条目的来源追加到保留项 `sources`。
- **覆盖声明合并**：`_unified_coverage` 合并页面文字覆盖与逐图 `textReview`/`vision` 状态，
  任一环节不完整 → `coverage.complete=False` → 报告降级 INCOMPLETE；
  vision 模式校验视觉条数 == 提取图片数；未提取到图片时如实追加警告。
- **`host_permissions: <all_urls>` 保留但理由变化**：`captureVisibleTab` 已移除，
  保留是因为后端地址用户可配置（任意源），`background.js` 的 `fetch` 需要跨源主机权限。

## 数据流

```
扩展「直送」按钮
  → content.js: autoScroll 滚动整页触发懒加载（可「终止」提前收尾）
  → 序列化 document.documentElement.outerHTML
  → background.js: GET /api/scans/mode（仅用于提示文案）
  → POST /api/scans/unified（multipart：url + html + productName/brand/description/platform；无 files）
  → engine.create_unified():
        阶段 = UNIFIED_PAGE_STAGES(7) [+ Image text analysis(llm/vision)] [+ Image visual analysis(vision)]
               + UNIFIED_TAIL_STAGES(3)
        Image extraction: 从页面源码提取 imageUrls → download_image → OCR 预筛 → 落盘 page 图片目录
        OCR processing: 逐图 OCR，仅保留识别到文字的块
        Image text analysis: OCR 图片文字送语言模型（llm/vision 模式）
        Image visual analysis: 每张图片送视觉模型（vision 模式，带 OCR 上下文）
        Page content analysis: 网站文字 规则初筛 → LLM 判决/补充 → 合规重写
        Cross-source deduplication → AI synthesis → Report
  → 报告在 UI / GET /api/reports/{id}/html 渲染：
    AI 综合总结（置顶）→ 统一扫描覆盖声明 → 页面源码审查（含页面图片逐图证据）
    → 图片画面风险 / 页面文字与图片文字风险
```

## 变更清单

共 **删除 2 个文件**（`capture-plan.js` 及其测试），**修改 15 个文件**，新增本留痕目录。

| 文件 | 变更 |
|------|------|
| `extension/capture-plan.js`、`extension/tests/capture-plan.test.js` | **删除**：截图规划纯函数随截图功能移除成为死代码 |
| `extension/background.js` | 移除全部截图逻辑（`captureSlices`/`scrollTab`/`dataUrlToBlob`/`capture-abort` 等），`sendUnifiedScan` 直接 POST 页面源码；`fetchScanMode` 仅用于 toast 模式标签 |
| `extension/content.js` | 保留滚动加载；移除 metrics 采集与截图进度监听；「终止」只停滚动加载；toast 模式标签改为图片审查语义 |
| `extension/manifest.json` | 版本 `1.3.0 → 1.4.0`，描述同步 |
| `extension/README.md` | 整篇重写：滚动加载→直送源码→后端提取图片按模型审查；权限说明更新 |
| `Agent/app/engine.py` | 统一扫描重写：`UNIFIED_IMAGE_STAGES`；`create_unified` 移除 blobs/shot；`_run_unified` 新增两个图片审查阶段；`_unified_coverage` 合并逐图状态 |
| `Agent/app/main.py` | `POST /api/scans/unified` 移除 `files`；`GET /api/scans/mode` 移除 `screenshots` 字段 |
| `Agent/app/uploads.py` | 删除 `UNIFIED_EXTRA_BYTES`；`/api/scans/unified` 上限回归 `MAX_REQUEST_BYTES` |
| `Agent/app/pipeline/report.py` | unified 分支：单 page product 直接产出 `image_evidence`；`content_type` 按 mode 三档 |
| `Agent/app/pipeline/synthesis.py` | 注释同步（「截图审查」→「页面图片审查」） |
| `Agent/scripts/render_html_report.py` | 失败文案与 `render_sections` docstring 同步 |
| `Agent/tests/test_images_backend.py` | 统一扫描用例重写（行为矩阵三档 + 图片打桩 + 去重断言） |
| `UI/js/report-detail.js` | `renderUnified` 重写：页面部分新增「页面图片与逐图审查」证据卡；findings 拆为图片画面风险 / 页面文字与图片文字风险 |
| `UI/pages/search.html` | 扩展卡片文案同步 |
| `UI/tests/image-review.test.js` | unified 夹具与用例重写 |
| `README.md` | 统一扫描能力行与 API 表两行同步 |

## 生效方式

- 后端（Agent）与 UI 改动需重建容器：`docker compose up -d --build`。
- 扩展改动需在 `chrome://extensions` 重新加载（版本徽标应显示 **v1.4.0**），再刷新商品页。
- `extension.zip` 由 UI 镜像构建时从 `extension/` 打包，无需手工重打。

## 验证

见 `验证记录.md`。
