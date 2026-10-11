# 跨境电商多语种合规审查平台

**OCR（识别商品图/单据文字）+ LLM/RAG（多语种合规审查、敏感词识别、自动生成审查报告）** 的全栈 Docker 应用。

一条命令启动，无任何凭据也能完整运行（内置规则引擎 + 本地 OCR）；配置 LLM 凭据后自动升级为 **LLM + RAG 法规知识库增强审查**。

## 快速开始

```bash
docker compose up --build
```

打开 **http://localhost:18271**

| 入口 | 说明 |
|------|------|
| `http://localhost:18271` | Web 控制台（Scan / Reports / Settings） |
| `http://localhost:18271/api/health` | Agent 健康检查（OCR / LLM / 知识库状态） |
| `http://ui/demo/product.html` | 内置演示商品页（Exact Scan 直接粘贴这个 URL） |

### 可选：启用 LLM 增强

```bash
# Windows PowerShell
$env:LLM_API_KEY="sk-..."
$env:LLM_BASE_URL="https://api.openai.com/v1"   # 任何 OpenAI 兼容端点（DeepSeek / 通义 / Moonshot / Ollama 均可）
$env:LLM_MODEL="gpt-4o-mini"
docker compose up --build
```

也可以在 Web 控制台 **Settings** 页直接填写并保存（存于服务端 SQLite，不写入镜像）。未配置时系统自动走 **零接入路径**：358+ 条敏感词规则 + 四维度正则引擎，报告会如实声明检测覆盖范围。

## 架构

```
┌──────────────────────────────┐         ┌───────────────────────────────────┐
│  UI  (nginx, :18271)          │  /api   │  Agent  (FastAPI, :8000)          │
│  ├─ pages/  扫描/报告/设置    │ ──────► │  ├─ engine    扫描引擎(线程/并发)  │
│  ├─ services/ REST 客户端     │         │  ├─ pipeline.ocr   RapidOCR 中英   │
│  └─ demo/   内置演示商品页     │         │  ├─ pipeline.rules 敏感词+四维规则 │
└──────────────────────────────┘         │  ├─ pipeline.rag   BM25 法规检索   │
                                         │  ├─ pipeline.llm   OpenAI 兼容    │
                                         │  ├─ pipeline.fetch 页面抓取/抽取  │
                                         │  ├─ pipeline.report HTML 报告     │
                                         │  ├─ references/  法规知识库(RAG)  │
                                         │  └─ SQLite（卷 agent-data 持久化）│
                                         └───────────────────────────────────┘
```

- **UI/**：纯静态前端（原生 HTML/JS，Nerv 设计系统），nginx 伺服并把 `/api` 反向代理到 Agent，无 CORS。
- **Agent/**：审查智能体服务。`references/` 的 6 部法规知识库（广告法 / 跨境法规 / 商标知产 / 平台政策 / 敏感词 / 升级分诊）同时服务于：① 内置规则引擎（358+ 词条）；② BM25 检索增强，为 LLM 提供上下文。

## 功能

- **Exact Scan**：粘贴商品 URL → 8 阶段流水线（URL 校验 → 页面发现 → 商品识别 → 信息抽取 → 图片提取 → OCR → 合规分析 → 报告生成）。真实抓取页面、解析 JSON-LD/OG 结构化数据、下载图片、OCR 识别图中文字（中英）、规则+LLM 审查。
- **Search Scan**：平台 + 关键词 → DuckDuckGo 站内搜索真实发现商品页 → 并发分析（并发数可在 Settings 调）。搜索不可达时自动降级到内置 demo 目录（任务中标注 `demoFallback`），流水线其余环节照常真实执行。
- **商品图片审查**：新建页文本直审下方上传同一商品的 1–8 张图片（JPEG/PNG/WebP，单张 ≤ 8 MiB、合计 ≤ 32 MiB）→ 5 阶段流水线（图片加载 → OCR → 文字合规分析 → 视觉画面分析 → 报告生成）。视觉模型独立配置（设置页或 `VISION_*` 环境变量），与文本 LLM 互不借用；未配置时本地 OCR + 规则照常产出，但报告如实标记「审查不完整」，不得判定通过。
- **文本直审（Quick Review）**：粘贴任意语种文案，立即返回敏感词/合规扫描结果与整体评级。
- **报告**：任务级报告含严重度统计、逐条 findings（定位原文 + 法规依据 + 整改建议）；一键下载 **HTML 可视化报告**（原图热点框高亮违规文字区域 + 检测覆盖声明）。
- **停止/恢复**：运行中的扫描可 Stop，随时 Resume；服务重启后遗留任务自动标记为 stopped。
- **设置**：LLM（OpenAI 兼容）/ 视觉模型 / OCR / 扫描参数在线配置，Test Connection 为真实探测。

## 风险覆盖（四维度）

| 维度 | 内容 |
|------|------|
| A · 知识产权 | 商标/品牌词（Apple、Nike、Disney…）、侵权暗示（style/inspired/同款/平替） |
| B · 广告违规 | 绝对化用语（中英）、虚假保证、无依据背书（FDA/临床/医生推荐）、医疗功效声称 |
| C · 平台政策 | 联系方式/外链、促销价格信息、评论操控（好评返现/5-star） |
| D · 跨境法规 | 认证声称（CE/FCC/RoHS 需举证）、危险品/出口管制暗示、政治敏感词 |

> 查不到不等于安全：在审未公开的专利、刚受理的商标、未入库的版权登记，任何路径都看不见。每份报告均含检测覆盖声明。

## API 摘要

```
POST /api/scans/images       multipart(files, productName, brand, description, platform)
                                                      上传商品图片并创建后台任务
POST /api/scans/exact        { target }                 创建精确扫描
POST /api/scans/search       { platform, keyword }      创建搜索扫描
GET  /api/scans/{id}/status                           轮询进度
POST /api/scans/{id}/stop | /resume                   停止 / 恢复
GET  /api/reports | /api/reports/{id}                 报告列表 / 详情
GET  /api/reports/{id}/html                           下载 HTML 可视化报告
POST /api/review             { text, platform }       文本直审
GET/PUT /api/settings        POST /api/settings/test  设置与真实连通性测试
GET  /api/health                                      健康检查
```

## 开发

```bash
# 后端
cd Agent
pip install -r requirements.txt
uvicorn app.main:app --port 8000

# 前端（任意静态服务器，需把 /api 代理到 :8000，或直接调 CORS 已放开的后端）
cd UI
python -m http.server 18271
```
以下路径为工作留痕文件夹
.traces/