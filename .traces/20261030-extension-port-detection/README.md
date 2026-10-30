# 20261030 — 扩展安装状态检测：解除端口硬编码

## 用户反馈

> 新建页的浏览器扩展卡片右上角扩展安装状态显示不对
> 安装了已经，但显示未安装

## 根因

控制台端口与扩展写死的端口不一致：

| 位置 | 端口 |
|------|------|
| `docker-compose.yml`（ui 映射，实际运行中） | **18310** |
| `extension/manifest.json` `host_permissions` / `content_scripts.matches` | 18271 |
| `extension/background.js` / `popup.js` `DEFAULT_BACKEND` | 18271 |
| README / 留痕中的文档端口 | 18271 |

「新建」页的安装检测依赖 [marker.js](../../extension/marker.js) 在 `<html>` 上写
`data-cp-extension`，而 marker.js 的注入条件是 manifest 的 `matches`。
控制台在 18310 时该 content script 根本不会被注入 → `search.js` 读不到属性 → 判定「未安装」。

`docker ps` 确认 `ingrid-ui` 映射为 `0.0.0.0:18310->80/tcp`；
`netstat` 确认 18271 空闲（不存在端口冲突，18310 属人为改动）。

## 修法（用户选定：与端口解耦）

依据 Chrome 官方匹配模式文档：

> `<scheme>://<host>:<port>/<path>` —— **port (optional)**：Port to match.
> By default, this is treated as a wildcard with the same behavior as `:*`.
> 「Match patterns match all ports unless an explicit port is specified.」
> 「`http://localhost/*` — Matches any localhost port.」

即**匹配模式不写端口就等价于任意端口**。因此把 `http://localhost:18271/*`
改为 `http://localhost/*` + `http://127.0.0.1/*`，即可适配任意本地端口，
无需给每个端口都写一条、也无需引入新的检测机制或权限。

## 变更清单

| 文件 | 变更 |
|------|------|
| `extension/manifest.json` | `host_permissions` → `localhost` / `127.0.0.1` 任意端口；marker content script `matches` 同上；`content.js` 的 `exclude_matches` 同步去掉端口并补 `127.0.0.1` |
| `extension/marker.js` | 注释说明「端口不限」的依据 |
| `extension/README.md` | 补充「控制台换端口无需改扩展」的说明 |

## 生效方式（重要）

manifest 变更**必须重新加载扩展**才生效：

1. 若扩展是从仓库 `extension/` 目录「加载已解压的扩展程序」安装的：
   打开 `chrome://extensions` → 点该扩展的「重新加载」→ 刷新控制台页面。
2. 若是从控制台下载的 `extension.zip` 解压安装的：
   `docker compose up -d --build ui`（Dockerfile 在镜像构建期打包 `extension/`）
   → 重新下载 `/extension.zip` → 覆盖解压目录 → 在 `chrome://extensions` 重新加载。

## 遗留提示

`background.js` / `popup.js` 的 `DEFAULT_BACKEND` 仍是 `http://localhost:18271`。
它只影响**首次使用且未在扩展弹窗里配置后端地址**的场景（送审请求的目标地址），
不影响本次的安装状态检测。控制台不是 18271 时，请在扩展弹窗里把后端地址改成实际端口
（弹窗里「打开控制台 →」链接会跟随该值）。

## 验证

见 `验证记录.md`。
