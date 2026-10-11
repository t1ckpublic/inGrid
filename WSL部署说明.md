# WSL + 宝塔 部署说明（compliance-scanner）

部署完成时间：本次会话 · 目标：把本应用跑在 WSL Ubuntu-22.04 里（该 WSL 已装有宝塔面板）

---

## 一、访问地址

| 入口 | 地址 | 说明 |
|---|---|---|
| Web 控制台 | **http://localhost:18271** | 从 Windows 浏览器直接访问（WSL2 端口转发） |
| 健康检查 | http://localhost:18271/api/health | 返回 OCR / LLM / 知识库状态 |
| 扩展下载 | http://localhost:18271/extension.zip | 「新建」页的下载按钮同源 |
| 演示商品页 | http://localhost:18271/demo/product.html | 可用浏览器扩展悬浮按钮直接送审 |
| 宝塔面板 | http://localhost:1000 | 面板端口是 1000（不是默认 8888） |

---

## 二、部署位置与结构

```
WSL Ubuntu-22.04
  /www/wwwroot/compliance-scanner/          ← 部署副本（从桌面项目拷入）
    ├── docker-compose.yml                  ← 未修改
    ├── csctl.sh                            ← 新增控制脚本（已软链到 /usr/local/bin/csctl）
    ├── Agent/Dockerfile (+ .orig 备份)      ← 仅加国内源，见第四节
    └── UI/Dockerfile    (+ .orig 备份)      ← 仅加国内源

Docker
  ├── 镜像 compliance-scanner-agent  896MB
  ├── 镜像 compliance-scanner-ui     49.3MB
  ├── 容器 compliance-agent          内部 8000，未映射到宿主
  ├── 容器 compliance-ui             0.0.0.0:18271 → 80
  ├── 网络 compliance-scanner_default
  └── 卷   compliance-scanner_agent-data → /srv/data（SQLite + 商品图）
```

> 桌面上的原始项目**没有被修改**，只在部署副本里改了 Dockerfile。

---

## 三、常用命令

```bash
# 在 WSL 任意终端（root，或已加入 docker 组的 biu）
csctl status      # 容器状态
csctl start       # 启动
csctl stop        # 停止
csctl restart     # 重启
csctl logs agent  # 看 agent 日志（ui 同理）
csctl health      # 健康检查（格式化 JSON）
csctl rebuild     # 改代码后重建并启动
csctl url         # 打印访问地址
```

`biu` 已被加入 `docker` 组，**下次登录 WSL 后**即可免 sudo 使用 docker（本次会话内仍需 root：`wsl -u root`）。

从 Windows 侧操作：

```powershell
wsl -d Ubuntu-22.04 -u root -e bash -lc "cd /www/wwwroot/compliance-scanner && docker compose ps"
```

---

## 四、对 Dockerfile 做了什么修改（仅部署副本）

| 文件 | 修改 | 原因 |
|---|---|---|
| `Agent/Dockerfile` | apt 源 `deb.debian.org` → `mirrors.ustc.edu.cn`（运行时 sed） | 官方源在国内只有 100KB/s |
| `Agent/Dockerfile` | 新增一行写入 `/etc/apt/apt.conf.d/99retry`（`Acquire::Retries 5`、关闭 pipelining） | 规避镜像源的突发并发限流 403 |
| `Agent/Dockerfile` | pip 加 `-i https://mirrors.ustc.edu.cn/pypi/simple --retries 10 --timeout 60` | 官方 PyPI 仅 40KB/s |
| `UI/Dockerfile` | apk 源 `dl-cdn.alpinelinux.org` → `mirrors.ustc.edu.cn` | 同上 |

原文件备份为同目录 `*.orig`。

**实测镜像源速度（供以后参考）**：
`ustc 26.6 MB/s` · `tuna 25.7 MB/s` · `bfsu 26.0 MB/s` · `aliyun 0.10 MB/s` · `pypi.org 0.04 MB/s`。
注意：**清华源会对突发并发请求返回 403（限流）**，apt 一次性下 92 个包时 86 个被拒；中科大源未出现该问题。

---

## 五、验证结果（真实执行）

| 项目 | 结果 |
|---|---|
| 容器状态 | agent `Up (healthy)`、ui `Up 0.0.0.0:18271->80` |
| 健康检查 | `ocr.ok=true`（RapidOCR PP-OCRv4 中英就绪）、知识库 **102 chunks / 6 部法规** |
| 文本直审 | 违规模拟文案 → `overall=HIGH`，13 条 High |
| 端到端扫描（扩展直送 demo 页） | 任务 completed，**2 张商品图下载落盘**、**2 段 OCR**（en 0.974 / zh 0.968，中文图识别出「最好用第一名 · 治疗失眠…好评返现」）、**80 条 findings**（High 59 / Medium 21） |
| HTML 报告 | HTTP 200，109KB（图片 base64 内嵌 + 热点框） |
| 数据持久化 | `compliance.db`：tasks 2 / products 2 / findings 135；图片在 `/srv/data/images/PROD-xxx/` |
| Windows 侧访问 | `localhost:18271` 页面 200、`/api/health` 正常、`/extension.zip` 11832 字节 |

**注意**：做端到端演示时，扫描目标要用 `http://ui/demo/product.html`（compose 服务名，agent 容器内可解析）。
若用 `http://localhost:18271/demo/product.html`，agent 容器里的 localhost 指向它自己 → 图片下载不到，`images=0`、`OCR=0`。

---

## 六、环境要点（排查时先看这里）

1. **WSL 可以直连国内源，但连不上 Docker Hub / Google**（`registry-1.docker.io` 超时）。
   Docker daemon 已配好镜像源（`/etc/docker/daemon.json`：daocloud / 1ms / kubesre），拉基础镜像没问题。
2. **Windows 上的代理（`127.0.0.1:7897`）WSL 用不了** —— NAT 模式下 WSL 的 127.0.0.1 是它自己，而 Clash 未开放局域网。要用代理需把 WSL 改成 mirrored 网络模式（`.wslconfig` 里 `networkingMode=mirrored`），但那会重启整个 WSL，**会中断你正在跑的青龙面板与 collabora**，本次没有动。
3. **宝塔面板端口 1000**，已在跑 Bt-Panel + Bt-Task；`/www/wwwroot` 下已有站点 `www.biuumika.fun`（占用 80/443）。
   → 所以本应用刻意用 **18271** 这个非标端口，不碰宝塔现有 nginx 配置。
4. 宝塔只装了 `dk_qinglong / redis / webssh` 三个插件，**没有 Docker 管理器插件**，本次直接用 `docker compose` CLI 部署。
5. WSL 里 Docker 由 systemd 管理（`systemd=true`）；容器 `restart: unless-stopped`。
   Windows 重启后，需要先有一次 WSL 启动动作（打开任意 WSL 终端即可）Docker 才会拉起这些容器。

---

## 七、可选：在宝塔里加一个域名/反代入口

不想记端口，可以在宝塔「网站」里新建站点并反代到本应用（不改动现有站点）：

1. 宝塔 → 网站 → 添加站点（域名填你想要的，例如 `scanner.biuumika.fun`，或用非 80 端口）
2. 该站点 → 反向代理 → 目标 URL 填 `http://127.0.0.1:18271`
3. 注意：本应用前端会请求 `/api/...` 与 `/extension.zip`，反代必须**保留这些路径**（不要加子路径前缀 `/scanner`），否则前端会 404。

---

## 八、尚未处理的事项（按重要性）

1. **未配置 LLM 凭据** → 当前走"零接入路径"（内置规则库）。要启用 LLM/RAG 增强，在控制台 Settings 页填 OpenAI 兼容端点，或给容器加环境变量 `LLM_API_KEY / LLM_BASE_URL / LLM_MODEL`。
2. **安全（强烈建议先修）**：`Agent/app/main.py` 里 CORS 是 `allow_origins=["*"]`，且全部 `/api/*` 无鉴权、`GET /api/settings` 明文回显 apiKey。现在服务监听 `0.0.0.0:18271`，同网段任何设备都能读写配置。
   → 若只是本机自用，把 compose 的端口映射改成 `127.0.0.1:18271:80` 即可立刻收敛暴露面。
3. **抓取层无 SSRF 防护**：`/api/scans/exact` 可让容器请求任意 URL（含内网）。
4. **搜索扫描入口在 UI 上不可达**（前端已改为扩展直送），只能用 API 调用。
5. 容器内 `settings`（含 apiKey）是明文 JSON，未加密。
