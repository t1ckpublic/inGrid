<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/icon/icon-white.png">
  <img src="images/icon/icon-black.png" alt="inGrid" width="260">
</picture>

<h1>inGrid</h1>

**跨境电商商品合规智能体**

图文双模态 · 25 平台画像 · 零凭据可运行 · 每条结论可追溯

[![BRICS2026-ST-143](https://img.shields.io/badge/BRICS2026--ST--143-AI%20%2B%20Application%20Innovation%20and%20Security%20Design-c8102e)](#)
[![Zero Credentials](https://img.shields.io/badge/runs%20with-zero%20credentials-2ea44f)](#)
[![Docker](https://img.shields.io/badge/docker%20compose-up-2496ED?logo=docker&logoColor=white)](#)

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](#)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](#)
[![RapidOCR](https://img.shields.io/badge/OCR-RapidOCR%20ONNX-5C3EE8)](#)
[![LLM](https://img.shields.io/badge/LLM-OpenAI%20Compatible-412991?logo=openai&logoColor=white)](#)
[![RAG](https://img.shields.io/badge/RAG-BM25-6f42c1)](#)
[![Chrome MV3](https://img.shields.io/badge/Chrome-Manifest%20V3-4285F4?logo=googlechrome&logoColor=white)](#)
[![SQLite](https://img.shields.io/badge/SQLite-persistent-003B57?logo=sqlite&logoColor=white)](#)

</div>

> **参赛项目** · 2026「一带一路」暨金砖国家技能发展与技术创新大赛<br>
> **BRICS2026-ST-143 ·「AI + 应用创新与安全设计」**

inGrid 把跨境商品上架前的合规审查，做成一条从商品页到可复核报告的流水线：**规则负责确定性初筛，OCR / 视觉模型负责看图，LLM + RAG 负责语境与依据，报告如实声明查了什么、没查什么。**

它不是“接了一个大模型”的聊天工具，而是一套可以现场演示、可以私有化部署、可以在没有模型密钥时继续工作的审查系统。

<p align="center">
  <a href="#设计原则">设计原则</a> ·
  <a href="#核心能力">核心能力</a> ·
  <a href="#架构总览">架构</a> ·
  <a href="#审查流水线">流水线</a> ·
  <a href="#部署">部署</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#安全设计">安全</a> ·
  <a href="#质量与边界">边界</a>
</p>

---

## 设计原则

| 原则 | 具体做法 | 对用户的意义 |
|---|---|---|
| **规则先行** | 358 条词条 + 13 条结构化正则全量初筛；LLM 只复核命中项并补充发现 | 成本可控、结果可解释，不把整篇文案直接丢给模型 |
| **证据优先** | 每条 finding 保留原文定位、类别、严重度、法规依据与整改建议 | 卖家知道“改哪一句、为什么改” |
| **失败即封闭** | 模型超时、输出不合法、视觉能力缺失时，报告标记覆盖不完整 | 不把“没查到”包装成“通过” |
| **零凭据可用** | 无 LLM / 视觉模型时，规则引擎 + 本地 OCR 仍能产出报告 | 先跑起来，再按需增强 |
| **数据默认本地** | 单机部署、属主隔离、图片重编码、页面源码不落库 | 敏感商品数据不必默认上传云端 |

---

## 核心能力

| 能力 | 输入 | 说明 |
|---|---|---|
| **Exact Scan** | 商品 URL | 8 阶段流水线：URL 校验 → 页面发现 → 商品识别 → 信息抽取 → 图片提取 → OCR → 合规分析 → 报告 |
| **Search Scan** | 平台 + 关键词 | 发现商品页后并发分析；搜索不可达时降级到内置 demo 目录，流水线其余环节照常执行 |
| **Unified Scan** | 浏览器扩展直送页面源码 | 适配登录墙 / 反爬页面；后端按已配置的模型自动选择审查路径 |
| **Image Scan** | 1–8 张商品图 | 图片加载 → OCR → 文字合规 → 视觉画面审查 → 报告；未配置视觉模型时标记「审查不完整」 |
| **Quick Review** | 任意文案 | 即时敏感词 / 合规扫描与整体评级 |
| **HTML 报告** | 任务结果 | 严重度统计、逐条 findings、原图热点框、检测覆盖声明 |
| **人工复核** | finding | 六态复核：待复核 / 已确认 / 已驳回 / 需补证据 / 不确定 / 已修复；AI 原文不被修改 |
| **法规知识库** | PDF / TXT / MD / DOCX | 自动提取分块，纯 Python BM25 检索；个人库 / 公共库；时效标记与检索测试 |
| **组件化仪表盘** | 任务数据 | 12 个可编排组件：扫描趋势、流水线阶段、LLM 质量、风险分布、待办等 |

> [!NOTE]
> 控制台 New 页当前主推 **3 类入口**：扩展直送、图片审查、文本直审。Exact / Search 保留在 API 与服务层，便于接入 ERP 或批量工具；不要把“五种审查能力”误读成“控制台有五个入口”。

### 审查能力如何协同

- **确定性层**：URL / SSRF 校验、页面抓取、商品抽取、图片提取、规则初筛。
- **模型层**：LLM 复核命中项并补充发现；视觉模型审查图片画面；OCR 识别图中文字。
- **证据层**：BM25 从 7 份法规与政策文档中检索可引用片段，汇总为 findings、风险等级与 HTML 报告。
- **治理层**：六态人工复核、审计日志、检测覆盖声明、按用户隔离的数据与设置。

---

## 架构总览

```mermaid
flowchart TB
  subgraph ACCESS [访问层]
    direction LR
    WEB["Web 控制台<br/>12 个页面 · 12 个仪表盘组件"]
    BROWSER_EXT["Chrome MV3 扩展<br/>页面源码直送"]
    REST["REST API<br/>/api/*"]
  end

  subgraph EDGE [接入层]
    NGX["Nginx :18271<br/>静态资源 + /api 反向代理"]
  end

  subgraph APP [后端服务]
    MAIN["main.py<br/>REST 路由"]
    AUTH["auth.py<br/>会话 · CSRF · 限流"]
    ENGINE["engine.py<br/>扫描引擎 · stop/resume"]
  end

  subgraph PIPE [审查流水线]
    FETCH["fetch.py<br/>页面抓取 / 商品抽取"]
    REVIEW["review.py<br/>规则 → LLM 编排"]
    IMG["image_review.py<br/>OCR + 视觉审查"]
    REPORT["report.py<br/>HTML 报告 / 覆盖声明"]
    RULES["rules.py<br/>358 词条 + 13 正则"]
    RAG["rag.py<br/>BM25 法规检索"]
  end

  subgraph DATA [数据与知识]
    DB[("SQLite<br/>16 张表")]
    VOL[("agent-data<br/>/srv/data")]
    KB["references/<br/>7 份法规/政策文档"]
    IMGS["图片存储<br/>/srv/data/images"]
  end

  subgraph EXTERNAL [外部服务]
    LLM["OpenAI 兼容 LLM"]
    VLM["视觉模型 API"]
    SITE["25 个电商平台"]
    DDG["DuckDuckGo"]
  end

  WEB --> NGX
  BROWSER_EXT --> NGX
  REST --> NGX
  NGX --> MAIN
  MAIN --> AUTH
  MAIN --> ENGINE
  ENGINE --> FETCH
  ENGINE --> REVIEW
  ENGINE --> IMG
  ENGINE --> REPORT
  REVIEW --> RULES
  REVIEW --> RAG
  IMG --> RULES
  REPORT --> DB
  ENGINE --> DB
  DB --- VOL
  IMGS --- VOL
  KB --> RAG
  FETCH --> SITE
  FETCH --> DDG
  REVIEW --> LLM
  IMG --> VLM
  IMG --> LLM
```

- **UI/**：纯静态控制台（原生 HTML / JS），由 nginx 伺服，负责页面与 `/api` 反向代理；构建时把 `extension/` 打包为 `extension.zip`。
- **Agent/**：FastAPI 审查服务，包含 16 个流水线模块、7 份法规/政策文档、SQLite 持久化与测试。
- **extension/**：Chrome MV3 扩展，滚动加载当前商品页后把页面源码直送后端，绕过登录墙与反爬。
- **数据**：`agent-data` 命名卷挂载到 `/srv/data`，保存 `compliance.db` 与商品图片。

---

## 审查流水线

以 Exact Scan 为例；Unified Scan 的输入来自浏览器扩展，后续审查路径一致。

```mermaid
flowchart TD
  A["用户粘贴商品 URL"] --> B{"已登录？<br/>Cookie + CSRF"}
  B -- 否 --> Z["401 未认证<br/>结束"]
  B -- 是 --> C["POST /api/scans/exact"]
  C --> D["写入 SQLite 任务<br/>线程池启动后台流水线"]
  D --> E{"URL 校验<br/>协议 / DNS / 内网"}
  E -- 拒绝 --> F["拒绝抓取<br/>安全策略拦截"]
  E -- 通过 --> G["页面发现 / 真实抓取"]
  F --> P["报告汇总"]
  G --> H{"商品识别"}
  H -- 失败 --> I["标记失败<br/>记录识别原因"]
  H -- 成功 --> J["信息抽取<br/>标题 / 价格 / 卖点 / 品牌"]
  J --> K["图片提取<br/>多通道 · 归一化 · ≤24 张"]
  K --> L["OCR<br/>RapidOCR 中英文"]
  L --> M{"已配置 LLM？"}
  M -- 是 --> N["LLM 复核 + RAG 增强<br/>规则命中项优先"]
  M -- 否 / 无凭据 --> O["本地规则路径<br/>358 词条 + 13 正则"]
  N --> P
  O --> P
  I --> P
  P --> Q["HTML 报告<br/>findings + 风险等级 + 热点框"]
  Q --> R["附加检测覆盖声明<br/>说明查了什么 / 没查什么"]
  R --> S["持久化 SQLite<br/>返回任务 ID 与轮询进度"]
```

运行中的任务由 `engine.py` 的阶段检查与 `stop/resume` 控制；服务重启后，遗留的进行中任务会被标记为 stopped。停止时序竞态属于当前待修复项，现场演示时避免在统一扫描中频繁点 Stop。

---

## 功能模块

```mermaid
flowchart LR
  subgraph ENTRY [入口]
    E1["Web 控制台<br/>扫描 / 报告 / 设置"]
    E2["Chrome 扩展<br/>页面源码直送"]
    E3["REST API"]
  end

  subgraph SCAN [扫描引擎]
    S1["Exact Scan"]
    S2["Search Scan"]
    S3["Unified Scan"]
    S4["Image Scan"]
    S5["Quick Review"]
  end

  subgraph AI [审查与证据]
    A1["OCR<br/>RapidOCR"]
    A1V["视觉模型<br/>画面审查"]
    A2["规则引擎<br/>358 词条 + 13 正则"]
    A3["LLM 复核<br/>结构化输出"]
    A4["RAG<br/>BM25 法规检索"]
    A5["综合结论<br/>多源结果合并"]
  end

  subgraph OUT [交付与治理]
    O1["findings + 风险等级"]
    O2["HTML 报告 + 热点框"]
    O3["检测覆盖声明"]
    O4["六态人工复核"]
    O5["仪表盘 / 审计日志"]
  end

  subgraph CONFIG [配置与知识]
    C1["多用户 / 权限"]
    C2["LLM / 视觉 / OCR 配置"]
    C3["法规知识库<br/>分块 + BM25"]
    C4["LLM 输入规则<br/>版本快照"]
  end

  E1 --> S1
  E1 --> S4
  E1 --> S5
  E2 --> S3
  E3 --> S1
  E3 --> S2
  S1 --> A1
  S2 --> A1
  S3 --> A1
  S3 --> A1V
  S4 --> A1
  S4 --> A1V
  S5 --> A2
  A1 --> A2
  A1V --> A2
  A2 --> A3
  A4 --> A3
  A3 --> A5
  A2 --> A5
  A5 --> O1
  O1 --> O2
  O2 --> O3
  O1 --> O4
  O1 --> O5
  C1 --> E1
  C2 --> A3
  C2 --> A1V
  C3 --> A4
  C4 --> A2
```

---

## 部署

```mermaid
flowchart LR
  USER["用户浏览器"] -->|HTTP :18271| PORT["宿主端口 18271 → ui:80"]
  EXT["Chrome 扩展<br/>浏览器内，非容器"] -->|POST /api/scans/unified| PORT

  subgraph COMPOSE [单主机 Docker Compose]
    direction TB
    UI["ingrid-ui<br/>nginx:1.27-alpine · :80<br/>静态页面 + /api 反代 + extension.zip"]
    AGENT["ingrid-agent<br/>python:3.12-slim · :8000<br/>Uvicorn + FastAPI + 健康检查 30s"]
    VOL[("agent-data<br/>/srv/data<br/>compliance.db + images")]
    UI -->|proxy_pass| AGENT
    AGENT --- VOL
  end

  PORT --> UI
  AGENT -->|HTTPS 可选| LLM["OpenAI 兼容 LLM"]
  AGENT -->|HTTPS| SITE["25 个电商平台"]
  AGENT -->|HTTPS| DDG["DuckDuckGo"]
```

| 组件 | 说明 |
|---|---|
| 宿主端口 | `18271 → ui:80` |
| `ingrid-ui` | nginx 1.27-alpine；静态控制台、`/api` 反向代理、`extension.zip` |
| `ingrid-agent` | Python 3.12-slim；Uvicorn / FastAPI；内部 `8000` |
| 持久化 | 命名卷 `agent-data` 挂载到 `/srv/data`，保存 SQLite 与图片 |
| 健康检查 | `/api/health`，每 30 秒；异常时标记 unhealthy，容器退出由 `unless-stopped` 自动拉起 |
| 外部服务 | LLM / 视觉模型 / 电商平台 / DuckDuckGo，均为可选或按需访问 |

> 当前是**单机私有化版本**：SQLite 单连接、进程内限流与任务态，不宣称高可用或水平扩展；生产化路线见[质量与边界](#质量与边界)。

---

## 快速开始

前置：Docker Desktop（或 Docker Engine + Compose 插件）。

```bash
# 1. 进入仓库
cd inGrid

# 2. 首次启动前指定管理员密码（不生成随机密码）
# Windows PowerShell:
$env:ADMIN_PASSWORD="your-strong-password"
# macOS / Linux:
export ADMIN_PASSWORD="your-strong-password"

# 3. 启动
docker compose up --build
```

打开 **http://localhost:18271**，使用 `admin` + 上面设置的密码登录。

| 入口 | 说明 |
|---|---|
| `http://localhost:18271` | Web 控制台（New / Projects / Reports / Settings） |
| `http://localhost:18271/api/health` | OCR / LLM / 视觉模型 / 知识库状态 |
| `http://localhost:18271/extension.zip` | Chrome 扩展下载 |
| `http://localhost:18271/demo/product.html` | 内置演示商品页，可直接用于 Exact Scan |

### 不用 Docker：本地一条命令

前置：**Python 3.10–3.12（推荐 3.12）**。不需要 Node、nginx 或 Docker。

```bash
# 首次启动：自动创建 .venv、安装 Agent 依赖、同时启动 UI + Agent
python start.py

# Windows 也可先指定管理员密码：
# $env:ADMIN_PASSWORD="your-strong-password"; python start.py

# 局域网访问：
python start.py --host 0.0.0.0 --port 18271

# 已安装依赖、跳过安装：
python start.py --no-install
```

`start.py` 会自动完成：

- 启动 FastAPI Agent（内部 `8000`）；
- 用 Python 标准库启动静态 UI（`18271`），并把 `/api` 代理到 Agent；
- 从 `extension/` 生成并伺服 `/extension.zip`；
- 首次运行且库中无用户时，交互询问 admin 密码（也可用 `ADMIN_PASSWORD` 环境变量）；
- `Ctrl+C` 同时停止 UI 与 Agent 两个进程。

数据默认在 `Agent/data/`（SQLite + 图片），与 Docker 的 `agent-data` 卷相互独立。若本机只有 Python 3.13/3.14，脚本仍会启动规则 / LLM / 报告链路，但 RapidOCR 会降级为不可用；安装 Python 3.12 后删除根目录 `.venv` 再运行即可恢复完整 OCR。自动化环境可加 `--no-prompt`。

### 可选：启用 LLM / 视觉模型

```bash
# Windows PowerShell
$env:LLM_API_KEY="sk-..."
$env:LLM_BASE_URL="https://api.openai.com/v1"
$env:LLM_MODEL="gpt-4o-mini"

# 视觉模型独立配置，仅用于图片画面审查
$env:VISION_API_KEY="sk-..."
$env:VISION_BASE_URL="https://api.openai.com/v1"
$env:VISION_MODEL="gpt-4o-mini"

docker compose up --build
```

也可以在控制台 **大模型（Models）** 页填写并保存。未配置时系统走零接入路径：358 条敏感词规则 + 四维正则引擎，报告会如实声明检测覆盖范围。

### 安全相关环境变量

| 变量 | 说明 |
|---|---|
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 首次启动且库中无用户时创建管理员；密码必须由部署者显式指定 |
| `ALLOWED_ORIGINS` | 默认同源；确需跨域时逗号分隔显式配置 |
| `SESSION_COOKIE_SECURE` | 置 `1` 时会话 Cookie 仅走 HTTPS |
| `SSRF_ALLOW_PRIVATE` | 默认封禁内网 / 回环地址；本地演示确需访问内网时置 `1` |

<details>
<summary><strong>忘记管理员密码：Docker 内重置</strong></summary>

库中已有用户时，修改环境变量不会重置密码；在运行中的容器里执行：

```bash
docker exec ingrid-agent python -c "
from app.auth import hash_password, reset_login_rate
from app import db

NEW = 'your-new-password'   # 改成新密码（至少 8 位）
u = db.get_user_by_name('admin')
assert u, 'admin not found'
salt, digest = hash_password(NEW)
db.update_user(u['id'], password_hash=digest, salt=salt, status='active')
db.delete_user_sessions(u['id'])
reset_login_rate('admin', '*')
print('password reset for user:', u['username'])
"
```

重置立即生效，无需重启容器；登录后请再修改为正式密码。

</details>

---

## 安全设计

| 设计原则 | 落地方式 |
|---|---|
| **零凭据可运行** | 无 LLM / 视觉模型时，规则引擎 + 本地 OCR 仍产出报告；不会因缺少密钥而不可用 |
| **不可信输入** | 商品文案、OCR 文字、网页源码、法规片段全部作为数据处理；指令与数据分离、零宽字符清洗、长度截断 |
| **结构化输出** | LLM 只接受固定 JSON；严重度映射到固定枚举；OCR 置信度 / 坐标必须合法，否则丢弃并标记不完整 |
| **失败即封闭** | 模型超时、输出不合法、视觉能力缺失 → 报告标记「审查不完整」，不得判定通过 |
| **最小权限** | 任务 / 商品 / finding / 报告 / 知识库 / 设置按属主隔离；越权统一 404；API Token 仅存 SHA-256 摘要 |
| **密钥保护** | 读取脱敏为掩码 + 末四位；日志与报告不打印；服务端设置按用户隔离；应用层未加密是已知边界 |
| **出站安全** | 协议白名单；DNS 全地址校验；重定向逐跳 ≤3；页面 6 MiB / 图片 12 MiB 截断 |
| **上传防护** | 中间件在 multipart 解析前按真实字节数拦截；覆盖伪造 Content-Length / chunked |
| **检测覆盖声明** | 每份报告强制声明查了什么、没查什么；不用不完整的报告宣称“安全” |

> 数据默认本地；使用外部 LLM / 视觉模型时，仅发送审查所需的文本或图片到用户配置的模型端点。换用本地模型（如 Ollama）可实现全内网。

---

## 质量与边界

> 当前基线用于开发交接与答辩防守，**不作为“全绿测试”或“生产级 SaaS”的宣传口径**。

| 项目 | 当前状态 |
|---|---|
| 后端测试 | 169 个用例收集；合并后复测 **160 通过 / 9 失败**（1 项停止竞态 + 8 项报告 / 图片断言） |
| 前端测试 | `global-search` 12 通过；`image-review` 有 1 项旧报告文案断言待同步 |
| 运行形态 | 单机 SQLite 单连接 + RLock；登录限流与任务态在进程内 |
| 控制台资源 | 12 页从 CDN 加载 Lucide / 字体，其中 11 页还加载 Tailwind；离线 / 内网演示前需本地化 |
| OCR 语种 | RapidOCR 当前中英文；文案侧 LLM 支持中英日德等 |
| 平台覆盖 | 25 个平台画像，22 个控制台可选；Coupang / Wildberries 等受风控影响，需现场实测 |
| 工程加固 | 容器当前以 root 运行；无 CI/CD；依赖仅写下界；CSP / HSTS 等安全响应头待补 |
| 许可证 | `Agent/` 采用 Apache License 2.0；根目录、`UI/`、`extension/` 尚无独立 LICENSE，正式分发前需统一 |

这些边界不影响单机演示，但会影响“能否上生产”的判断。我们选择在 README 里写清楚，而不是让评委在演示现场发现。

---

## API 摘要

所有接口默认要求登录会话（`/api/health` 与 `/api/auth/login` 除外）；完整路由见 `Agent/app/main.py`。

<details>
<summary><strong>展开主要端点</strong></summary>

| 分组 | 代表端点 |
|---|---|
| 扫描 | `POST /api/scans/exact` · `POST /api/scans/search` · `POST /api/scans/images` · `POST /api/scans/unified` |
| 任务 | `GET /api/scans` · `GET /api/scans/{id}` · `GET /api/scans/{id}/status` · `POST /api/scans/{id}/stop` · `POST /api/scans/{id}/resume` |
| 报告 | `GET /api/reports` · `GET /api/reports/{id}` · `GET /api/reports/{id}/html` · `DELETE /api/reports/{id}` |
| 商品 / 图片 | `GET /api/products/{id}` · `GET /api/products/{id}/ocr` · `GET /api/products/{id}/findings` · `GET /api/products/{id}/images/{filename}` |
| 复核 | `GET /api/reviews` · `GET/PUT /api/reviews/{finding_id}` |
| 知识库 | `GET/POST/PUT/DELETE /api/kb[/…]` · `GET /api/kb-search` |
| 规则 | `GET/POST/PUT/DELETE /api/rules[/…]` · `POST /api/rules/test` |
| 指标 | `GET /api/metrics/scan-trends` · `pipeline-stages` · `llm-quality` · `kb-status` · `risk-distribution` · `todos` |
| 认证 | `POST /api/auth/login` · `POST /api/auth/logout` · `GET /api/auth/me` · `GET/POST/DELETE /api/auth/tokens` |
| 管理 | `GET/POST/PUT/DELETE /api/admin/users` · `GET /api/admin/audit` · `GET /api/admin/overview` |
| 设置 | `GET/PUT /api/settings` · `POST /api/settings/test` |
| 健康检查 | `GET /api/health` |

</details>

---

## 本地开发

### 后端

```bash
cd Agent
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 前端

```bash
cd UI
npm install
npm run dev
# Vite 会把 /api 代理到 http://localhost:8000
```

生产环境由 nginx 伺服静态资源并反向代理 `/api`，见 `UI/nginx.conf`。

### 测试

```bash
cd Agent
python -m pytest -q

node UI/tests/global-search.test.js
node UI/tests/image-review.test.js   # 当前有 1 项旧文案断言待同步
```

---

## 支持的平台

内置 **25 个平台画像**，控制台下拉提供 **22 个平台**：

| 区域 | 平台 |
|---|---|
| 国际 | Amazon、eBay、Walmart、AliExpress、Etsy、Shopify、Temu |
| 亚太 | Shopee、Lazada、Rakuten、Mercari、Coupang、Flipkart |
| 欧洲 | Allegro、OTTO、Zalando、Ozon、Wildberries |
| 拉美 | MercadoLibre |
| 中国 | 淘宝、天猫、京东（另含 1688 / 苏宁 / 唯品会画像） |

各平台按真实页面结构适配标题、价格、卖点、描述、品牌、卖家与图集选择器；哈希类名使用前缀匹配。Coupang / Wildberries 等平台受风控影响，画像已建但需实测。

---

## 图片提取与图文审查

图片不是附件，是审查对象。提取链路专门处理真实页面的脏数据：

1. **多通道采图**：`<img>`、`srcset`、`<source>`、背景图、`data-*` 直链。
2. **主图区圈定**：`primary_image_class_prefixes` + `_match_primary`；Ozon / Wildberries 使用 `image_only_primary`，避免混入推荐位。
3. **尺寸归一化**：eBay `s-l140 → s-l1600`、淘宝 `_60x60 → 原图`、Flipkart `/image/<宽>/<高>/`、Allegro `/sNNN/ → /original/` 等。
4. **噪声拒收**：图标、精灵图、占位图、评论买家秀、店铺 logo、小于 300px 的图不进图集；单商品上限 24 张。
5. **懒加载**：`src` 为占位图时从 `data-src` 等属性取真图。

图片进入审查后，OCR 识别图中文字，视觉模型审查品牌 / 认证 / 功效暗示；未配置视觉模型时，报告标记「审查不完整」，不判定通过。

---

## 风险覆盖

| 维度 | 内容 |
|---|---|
| **A · 知识产权** | 商标 / 品牌词、侵权暗示（style / inspired / 同款 / 平替） |
| **B · 广告违规** | 绝对化用语、虚假保证、无依据背书、医疗功效声称 |
| **C · 平台政策** | 联系方式 / 外链、促销价格信息、评论操控 |
| **D · 跨境法规** | 认证声称（CE / FCC / RoHS 需举证）、危险品 / 出口管制暗示、政治敏感词 |

> **查不到不等于安全**：在审未公开的专利、刚受理的商标、未入库的版权登记，任何路径都看不见。覆盖声明比“通过”更重要。

---

## 目录结构

| 路径 | 作用 |
|---|---|
| `Agent/` | FastAPI 审查服务；16 个 pipeline 模块、7 份法规/政策文档、测试与脚本 |
| `UI/` | 静态控制台；12 个页面、12 个仪表盘组件、演示商品页 |
| `extension/` | Chrome MV3 扩展；页面源码直送与安装标记 |
| `images/` | 品牌图标（README 与 UI 共用） |
| `.traces/` | 45 轮迭代留痕：程序修改、功能新增、验证记录 |
| `start.py` | 无 Docker 一条命令启动 UI + Agent（本地开发 / 演示） |
| `docker-compose.yml` | 两容器 + 命名卷 `agent-data` |
| `README.md` | 本文件 |

---

## 工作留痕

每轮改动记录在 `.traces/YYYYMMDD-主题/`，包含 `README.md`（总览）、`程序修改.md`、`功能新增.md`、`验证记录.md`。这些记录用于复盘“为什么这样改”，而不是替代 Git 历史。

---

## License

`Agent/` 采用 [Apache License 2.0](Agent/LICENSE)。根目录、`UI/`、`extension/` 尚未放置独立 LICENSE；正式分发前应统一许可证与 NOTICE 范围。
