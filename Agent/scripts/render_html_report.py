#!/usr/bin/env python3
"""Render an ecommerce compliance review JSON file into a portable HTML report.

The renderer intentionally uses only the Python standard library so it can run
inside Codex/OpenClaw skill folders without dependency setup.

报告按“复核清单”组织：每条发现是一张可展开的卡片（等级、证据、处理建议、
法规依据、关联图片），配搜索/等级筛选、扫描覆盖声明、图片证据与发现索引，
并支持直接打印。
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import sys
import mimetypes
from pathlib import Path
from typing import Any


SEVERITY_CLASS = {
    "CRITICAL": "crit",
    "HIGH": "high",
    "MEDIUM": "medium",
    "LOW": "low",
    "INFO": "info",
    "PASS": "pass",
}

SEVERITY_LABEL = {
    "CRITICAL": "严重",
    "HIGH": "高",
    "MEDIUM": "中",
    "LOW": "低",
    "INFO": "提示",
    "PASS": "通过",
}

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4, "PASS": 5}

SOURCE_LABEL = {
    "rules": "规则",
    "ocr": "图片文字",
    "vision": "视觉",
    "llm": "语言模型",
}

STATUS_LABEL = {
    "completed": "已审",
    "failed": "失败",
    "not_configured": "未配置",
    "pending": "未完成",
    "running": "进行中",
    "skipped": "跳过",
    "not_needed": "无需审查",
}


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def severity_key(value: Any) -> str:
    key = str(value or "").upper()
    return key if key in SEVERITY_ORDER else "INFO"


def severity_class(value: Any) -> str:
    return SEVERITY_CLASS.get(severity_key(value), "info")


def severity_label(value: Any) -> str:
    return SEVERITY_LABEL.get(severity_key(value), "提示")


def read_image_data_uri(image_path: str | None, base_dir: Path) -> str:
    if not image_path:
        return ""
    path = Path(image_path)
    if not path.is_absolute():
        path = base_dir / path
    if not path.exists():
        return ""
    mime_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _source(value: Any) -> str:
    key = str(value or "")
    return SOURCE_LABEL.get(key, key)


def _short(text: Any, limit: int = 16) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[:limit] + "…"


def _status(value: Any, fallback: str = "未记录") -> str:
    if not isinstance(value, dict):
        return fallback
    status = str(value.get("status") or "")
    return STATUS_LABEL.get(status, status or fallback)


# ---------------- 数据整理 ----------------

def _norm_issue(item: dict[str, Any], index: int) -> dict[str, Any]:
    """把 build_report_data 的 issue 归一成复核卡片需要的字段。"""
    return {
        "id": f"R-{index:03d}",
        "severity": severity_key(item.get("severity")),
        "title": item.get("title") or item.get("problem") or "未命名发现",
        "description": item.get("description") or "",
        "problem": item.get("problem") or item.get("description") or "",
        "recommendation": item.get("recommendation") or "",
        "regulation": item.get("regulation") or "",
        "evidence": item.get("evidence") or "",
        "category": item.get("category") or "",
        "source": item.get("source") or "",
        "imageId": item.get("imageId") or "",
        "images": [i for i in as_list(item.get("images")) if i] or (
            [item["imageId"]] if item.get("imageId") else []),
        "categories": [c for c in as_list(item.get("categories")) if c],
        "mergedCount": item.get("mergedCount") or 1,
        "status": item.get("status") or "",
        "location": item.get("location") or "",
    }


def normalize_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = [_norm_issue(item, i) for i, item in enumerate(as_list(issues), start=1)]
    items.sort(key=lambda x: SEVERITY_ORDER.get(x["severity"], 9))
    # 先排序再编号：复核清单与发现索引的 F-001…F-NNN 是连续递增的阅读顺序
    for index, item in enumerate(items, start=1):
        item["id"] = f"R-{index:03d}"
    return items


def collect_evidence(data: dict[str, Any]) -> list[dict[str, Any]]:
    items = list(as_list(data.get("image_evidence")))
    for section in as_list(data.get("sections")):
        items.extend(as_list(section.get("image_evidence")))
    return items


def image_review_summary(evidence: list[dict[str, Any]]) -> dict[str, int]:
    total = len(evidence)
    vision_done = sum(1 for e in evidence if (e.get("vision") or {}).get("status") == "completed")
    ocr_done = sum(1 for e in evidence if (e.get("ocr") or {}).get("status") == "completed")
    return {"total": total, "visionDone": vision_done, "ocrDone": ocr_done}


# ---------------- 片段渲染 ----------------

def render_hero(issues: list[dict[str, Any]], scan_id: str,
                product_name: str, product_line: str, level: str, action: str) -> str:
    top = [i for i in issues if i["severity"] in ("CRITICAL", "HIGH")][:3]
    jumps = "".join(
        f'<a href="#{esc(i["id"])}">查看 {esc(_short(i["title"]))}</a>' for i in top
    )
    jump_html = f'<div class="jump">{jumps}</div>' if jumps else ""
    return f"""<section class="hero">
  <span class="kicker">商品合规审查　/　{esc(scan_id)}</span>
  <h1>{esc(product_name)}</h1>
  <p class="product">{esc(product_line)}</p>
  <div class="verdict"><b>整体风险：{esc(severity_label(level))}</b>{esc(action)}</div>
  {jump_html}
</section>
"""


def render_metrics(issues: list[dict[str, Any]], evidence: list[dict[str, Any]]) -> str:
    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0}
    for item in issues:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1
    cards = [
        f'<div class="metric"><span class="num">{len(issues)}</span><small>本报告的复核事项</small></div>',
        f'<div class="metric"><span class="num">{counts["CRITICAL"] + counts["HIGH"]}</span>'
        f'<small>高等级问题 · 优先处理</small></div>',
        f'<div class="metric"><span class="num">{counts["MEDIUM"]}</span><small>中等级问题</small></div>',
        f'<div class="metric"><span class="num">{counts["LOW"] + counts["INFO"]}</span><small>低等级 / 提示项</small></div>',
    ]
    summary = image_review_summary(evidence)
    if summary["total"]:
        cards.append(
            f'<div class="metric"><span class="num">{summary["visionDone"]} / {summary["total"]}</span>'
            f'<small>已完成独立视觉审查的图片</small></div>'
        )
    return '<div class="metrics">' + "".join(cards) + "</div>\n"


def render_coverage_note(coverage: dict[str, Any]) -> str:
    if not coverage or coverage.get("complete") is not False:
        return ""
    warnings = as_list(coverage.get("warnings"))
    reason = "；".join(str(w) for w in warnings[:3]) or "部分检查未完成"
    return (
        f'<div class="note"><b>扫描覆盖有缺口。</b> {esc(reason)}。'
        f'请补看缺口部分，再决定是否通过。<a href="#coverage">查看扫描覆盖</a></div>\n'
    )


def render_review_list(issues: list[dict[str, Any]]) -> str:
    if not issues:
        return """<section id="issues"><h2>复核清单</h2>
<div class="panel"><p>未发现规则库内风险。未发现风险不代表已核实授权或法律合规。</p></div></section>
"""
    cards = []
    for item in issues:
        sev = item["severity"]
        chips = "".join(
            f'<a href="#img-{esc(str(image).replace("IMG-", ""))}">{esc(image)}</a>'
            for image in item["images"]
        )
        evidence = item["evidence"] or item["description"] or "（未记录具体证据）"
        categories = " / ".join(item["categories"]) or item["category"]
        meta = " · ".join(x for x in (
            item["id"], categories, item["source"] and f"来源 {_source(item['source'])}",
            item["mergedCount"] > 1 and f"已合并 {item['mergedCount']} 条重复发现") if x)
        body = [
            f'<div class="evidence"><b>证据</b><p>{esc(evidence)}</p>{chips}</div>',
            "<dl>",
        ]
        if item["description"] and item["description"] != evidence:
            body.append(f'<dt>问题</dt><dd>{esc(item["description"])}</dd>')
        if item["location"]:
            body.append(f'<dt>位置</dt><dd>{esc(item["location"])}</dd>')
        body.append(f'<dt>处理建议</dt><dd>{esc(item["recommendation"] or "请人工复核后整改")}</dd>')
        if item["regulation"]:
            body.append(f'<dt>法规依据</dt><dd>{esc(item["regulation"])}</dd>')
        body.append("</dl>")
        cards.append(f"""<details class="issue" id="{esc(item["id"])}" data-sev="{esc(sev)}">
<summary><span class="tier {severity_class(sev)}">{esc(severity_label(sev))}</span>
<span><strong>{esc(item["title"])}</strong><small>{esc(meta)}</small></span>
<span class="chev" aria-hidden="true">⌄</span></summary>
<div class="body">{"".join(body)}</div></details>""")
    return f"""<section id="issues">
<h2>复核清单</h2>
<p class="muted fine">每条可展开查看证据、处理建议与法规依据。编号 R 对应复核事项，“发现索引”中的 F 编号对应原始发现。</p>
<div class="tools">
  <input id="query" type="search" placeholder="搜索问题、证据或编号" aria-label="搜索复核事项">
  <select id="sev" aria-label="按等级筛选">
    <option value="">全部等级</option>
    <option value="CRITICAL">严重</option>
    <option value="HIGH">高</option>
    <option value="MEDIUM">中</option>
    <option value="LOW">低</option>
    <option value="INFO">提示</option>
  </select>
  <button id="clear" type="button">清除筛选</button>
  <output id="count" aria-live="polite">共 {len(issues)} 项</output>
</div>
<div class="list" id="issue-list">
{"".join(cards)}
</div>
<p id="empty" hidden>没有匹配项。可清除筛选或换个关键词。</p>
</section>
"""


def render_synthesis(synthesis: dict[str, Any], removed: int = 0) -> str:
    if not synthesis:
        return ""
    status = synthesis.get("status")
    if status == "completed":
        parts = [f'<p>{esc(synthesis.get("summary"))}</p>']
        issues = as_list(synthesis.get("keyIssues"))
        actions = as_list(synthesis.get("actions"))
        if issues:
            parts.append('<h3>关键问题</h3><ul>' + "".join(f"<li>{esc(x)}</li>" for x in issues) + "</ul>")
        if actions:
            parts.append('<h3>整改行动</h3><ul>' + "".join(f"<li>{esc(x)}</li>" for x in actions) + "</ul>")
        model = synthesis.get("model")
        if model:
            parts.append(f'<p class="muted fine">总结模型：{esc(model)}</p>')
    elif status == "not_configured":
        parts = ["<p>未配置语言模型或视觉模型，本次仅使用内置规则库进行文字匹配，没有 AI 综合总结。</p>"]
    else:
        parts = [
            f'<p>{esc(synthesis.get("message") or "AI 综合总结不可用")}</p>',
            "<p>下方审查结果仍然有效，请人工阅读。</p>",
        ]
    if removed:
        parts.append(f'<p class="muted fine">跨来源去重：合并同一问题后移除重复条目 {removed} 条。</p>')
    return f"""<section class="panel synthesis">
<h2>AI 综合总结</h2>
{"".join(parts)}
</section>
"""


def render_image_audit(image: dict[str, Any], base_dir: Path) -> str:
    """有序扫描的原图热点标注：保留原有能力，放进图片证据区。"""
    if not image or not image.get("path"):
        return ""
    data_uri = read_image_data_uri(image.get("path"), base_dir)
    if not data_uri:
        return ""
    hotspots = []
    for index, hotspot in enumerate(as_list(image.get("hotspots")), start=1):
        number = hotspot.get("id", index)
        label = hotspot.get("label", "")
        border = " dashed" if hotspot.get("style") == "dashed" else ""
        hotspots.append(
            f'<div class="hotspot{border}" data-num="{esc(number)}" data-label="{esc(label)}" '
            f'style="left:{float(hotspot.get("x", 0))}%;top:{float(hotspot.get("y", 0))}%;'
            f'width:{float(hotspot.get("width", 10))}%;height:{float(hotspot.get("height", 10))}%;"></div>'
        )
    notes = "".join(
        f'<div class="audit-item"><strong>{esc(point.get("title", "图像风险"))}</strong>'
        f'<p>{esc(point.get("description"))}</p></div>'
        for point in as_list(image.get("notes"))
    )
    if image.get("action_required"):
        notes += (f'<div class="audit-item action-required"><strong>必须整改后再上架</strong>'
                  f'<p>{esc(image.get("action_required"))}</p></div>')
    return f"""<section class="panel">
<h2>原图审查页：关键侵权点高亮</h2>
<div class="audit-layout">
  <figure class="image-frame"><img src="{data_uri}" alt="{esc(image.get("alt", "原始产品图"))}">
  {"".join(hotspots)}</figure>
  <div class="audit-list">{notes}</div>
</div>
</section>
"""


def render_gallery(evidence: list[dict[str, Any]], base_dir: Path) -> str:
    if not evidence:
        return ""
    cards = []
    for item in evidence:
        image_id = str(item.get("imageId") or "IMG")
        anchor = "img-" + image_id.replace("IMG-", "")
        uri = read_image_data_uri(item.get("path"), base_dir)
        ocr = item.get("ocr") or {}
        vision = item.get("vision") or {}
        findings = as_list(item.get("findings"))
        ocr_text = esc(ocr.get("text") or "未识别出文字")
        finding_html = "".join(
            f'<li><span class="tier {severity_class(f.get("severity"))}">'
            f'{esc(severity_label(f.get("severity")))}</span> {esc(f.get("title"))}</li>'
            for f in findings
        )
        if not finding_html:
            finding_html = "<li class=\"muted\">该图未记录风险；不代表已核实授权或法律合规。</li>"
        vision_message = esc(vision.get("message") or "")
        image_html = f'<figure class="shot"><img src="{uri}" alt="{esc(image_id)}" loading="lazy"></figure>' if uri else ""
        cards.append(f"""<details class="image" id="{esc(anchor)}">
<summary><b>{esc(image_id)}</b>　OCR {esc(_status(ocr))} · 视觉 {esc(_status(vision))}</summary>
<div class="body">
  {image_html}
  <p class="fine"><b>识别文字：</b>{ocr_text}</p>
  <p class="fine"><b>视觉审查：</b>{esc(_status(vision))}{(" — " + vision_message) if vision_message else ""}</p>
  <ul class="mini">{finding_html}</ul>
</div></details>""")
    return f"""<details class="appendix" id="gallery">
<summary><span>图片证据与 OCR 记录 · {len(evidence)} 处</span>
<span class="sum-actions"><button type="button" class="expand-all" data-gallery-toggle data-state="closed">展开全部</button><span class="chev">⌄</span></span></summary>
<p class="fine muted">识别文字保留原用字。展开可查看原图与逐图发现。</p>
{"".join(cards)}
</details>
"""


def render_coverage(coverage: dict[str, Any], view: dict[str, Any] | None = None) -> str:
    if not coverage:
        return """<section class="panel coverage-missing" id="coverage">
<h2>扫描覆盖与判定依据</h2>
<p><strong>本报告未声明检测覆盖范围。</strong>无法据此判断哪些风险已核验、哪些未核验，
不得作为上架或采购决策的依据。</p>
</section>
"""
    if view:
        link = (f' <a href="{esc(view.get("objectUrl"))}" target="_blank" rel="noopener">商品原页 ↗</a>'
                if view.get("objectUrl") else "")
        rows = [
            ("对象", esc(view.get("object", "")) + link),
            ("审查路径", esc(view.get("path", ""))),
            ("覆盖限制", esc(view.get("limits", ""))),
            ("规则适用", esc(view.get("rules", ""))),
            ("统计口径", esc(view.get("stats", ""))),
        ]
        body = "".join(f"<dt>{label}</dt><dd>{value}</dd>" for label, value in rows)
        return f"""<section class="panel" id="coverage">
<h2>扫描覆盖与判定依据</h2>
<dl>{body}</dl>
</section>
"""
    checked = as_list(coverage.get("checked"))
    not_checked = as_list(coverage.get("not_checked"))
    warnings = as_list(coverage.get("warnings"))
    complete = coverage.get("complete")
    status = ("已完成配置的检查（不含下列法律核验）" if complete is True
              else "不完整，不能判定通过" if complete is False else "未记录完成状态")
    checked_html = "".join(f"<li>{esc(x)}</li>" for x in checked) or "<li>未注明</li>"
    gap_html = "".join(f"<li>{esc(x)}</li>" for x in not_checked) or "<li>未注明</li>"
    warn_html = "".join(f"<li>{esc(x)}</li>" for x in warnings)
    caveat = coverage.get(
        "caveat",
        "查不到不等于安全：在审未公开的专利、刚受理的商标、未入库的版权登记，任何一档都看不见。",
    )
    return f"""<section class="panel" id="coverage">
<h2>扫描覆盖与判定依据</h2>
<dl>
  <dt>审查路径</dt><dd>{esc(coverage.get("path", "未注明"))}</dd>
  <dt>覆盖状态</dt><dd>{esc(status)}</dd>
</dl>
<div class="coverage-grid">
  <div><h3>已核验</h3><ul>{checked_html}</ul></div>
  <div class="gap"><h3>未覆盖</h3><ul>{gap_html}</ul></div>
</div>
{f'<h3>检查警告</h3><ul>{warn_html}</ul>' if warn_html else ''}
<p class="caveat">{esc(caveat)}</p>
</section>
"""


def render_index(items: list[dict[str, Any]]) -> str:
    """原始发现对照索引：F 编号 → 检测来源 / 原等级 / 摘要 / 关联复核事项（R）。"""
    rows = []
    for item in items:
        image = (f'<a href="#img-{esc(str(item["imageId"]).replace("IMG-", ""))}">'
                 f'{esc(item["imageId"])}</a>') if item.get("imageId") else ""
        source = " · ".join(x for x in (_source(item.get("source")), image) if x) or "—"
        review = (f'<a href="#{esc(item["review"])}">{esc(item["review"])}</a>'
                  if item.get("review") else "—")
        rows.append(
            f'<tr><th scope="row">{esc(item["number"])}</th>'
            f'<td class="nowrap">{source}</td>'
            f'<td><span class="tier {severity_class(item.get("severity"))}">'
            f'{esc(severity_label(item.get("severity")))}</span></td>'
            f'<td>{esc(_short(item.get("title"), 90) or "—")}</td>'
            f'<td class="nowrap">{review}</td></tr>'
        )
    if not rows:
        rows.append('<tr><td colspan="5">未发现问题。</td></tr>')
    return f"""<details class="appendix" id="audit">
<summary>原始发现对照索引 · {len(items)} 条</summary>
<p class="fine muted">按原发现顺序编排，发现内容为摘要；等级沿用原扫描。来源列表示检测通道与审查上下文，
“关联复核事项”指向复核清单中的 R 编号。</p>
<div class="scroll"><table>
<thead><tr><th>编号</th><th>来源</th><th>原等级</th><th>原发现摘要</th><th>关联复核事项</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>
</details>
"""


def render_rewrite(rewrite: dict[str, Any]) -> str:
    if not rewrite:
        return ""
    title = rewrite.get("title")
    bullets = as_list(rewrite.get("bullets"))
    description = rewrite.get("description")
    parts = []
    if title:
        parts.append(f'<div class="copybox"><strong>建议标题</strong>{esc(title)}</div>')
    if bullets:
        parts.append('<div class="copybox"><strong>建议五点</strong><ol>' +
                     "".join(f"<li>{esc(item)}</li>" for item in bullets) + "</ol></div>")
    if description:
        parts.append(f'<div class="copybox"><strong>建议产品描述</strong>{esc(description)}</div>')
    if not parts:
        return ""
    return f"""<section class="panel">
<h2>合规改写版本</h2>
<div class="rewrite">{"".join(parts)}</div>
</section>
"""


def render_sources(sources: list[dict[str, Any]]) -> str:
    if not sources:
        return ""
    items = "".join(
        f'<li><a href="{esc(source.get("url", "#"))}" target="_blank" rel="noopener">'
        f'{esc(source.get("label", source.get("url", "Source")))}</a></li>'
        for source in sources
    )
    return f"""<section class="panel">
<h2>参考依据</h2>
<ul class="source-list">{items}</ul>
</section>
"""


# ---------------- 模板 ----------------

STYLE = r"""
:root{
  --ink:#172e32;--muted:#52676b;--teal:#00695b;--line:#d5e1dc;--paper:#fff;--bg:#f3f6f3;
  --sev-crit:#8c1d18;--sev-crit-bg:#fdecea;
  --sev-high:#913d1a;--sev-high-bg:#ffebdf;
  --sev-med:#8a5a00;--sev-med-bg:#fff4e0;
  --sev-low:#1d6f42;--sev-low-bg:#e8f5ee;
  --sev-info:#265b8a;--sev-info-bg:#e9f1f8;
}
*{box-sizing:border-box}
html{scroll-padding-top:20px}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.65 Inter,"Microsoft YaHei",system-ui,sans-serif}
header.bar{background:#fff;border-bottom:1px solid var(--line)}
main,.top,footer{max-width:1120px;margin:auto;padding:0 clamp(16px,4vw,44px)}
.top,nav,.tools,.row{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.top{min-height:62px;justify-content:space-between}
.logo{font:bold 23px Inter,system-ui;color:var(--teal);letter-spacing:-1px}
nav a,a{color:var(--teal);text-underline-offset:3px}
nav a{text-decoration:none;font-weight:600}
button,input,select{font:inherit;padding:7px 11px;border:1px solid #b9c9c2;background:#fff;color:var(--ink);border-radius:6px}
button,select,summary{cursor:pointer}
a:focus-visible,summary:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #478ad5;outline-offset:2px}
main{padding-top:26px;padding-bottom:40px}
.hero{background:#173f3d;color:#fff;padding:clamp(20px,4vw,38px);border-radius:14px}
.hero a{color:#d9f3dc}
.kicker,.num,th[scope=row]{font-family:"IBM Plex Mono",Consolas,monospace}
.kicker{color:#bcdacf;font-size:13px}
h1{font-size:clamp(26px,4.5vw,42px);letter-spacing:-.04em;line-height:1.25;margin:14px 0 8px}
.hero p{margin:4px 0}
.product{color:#d6e4df;font-size:14px}
.verdict{border-top:1px solid #597973;margin-top:19px;padding-top:15px}
.verdict b{color:#ffda9c;margin-right:12px}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(128px,1fr));gap:10px;margin:12px 0}
.metric,.panel,.list,.appendix{border:1px solid var(--line);border-radius:10px;background:#fff}
.metric{padding:12px 16px}
.num{font-size:26px;font-weight:650;color:var(--teal);line-height:1.25;display:block}
.metric small,.muted,small{color:var(--muted)}
.note{background:#fff6e4;border:1px solid #e9d6b3;padding:12px 16px;border-radius:8px;color:#654821;margin:10px 0}
.note a{color:#664510}
.panel,.appendix{padding:16px 20px;margin:15px 0}
.panel p,.appendix p{margin:4px 0 9px}
h2{font-size:23px;margin:22px 0 4px}
h3{font-size:16px;margin:12px 0 3px}
.tools{margin:12px 0;gap:9px}
.tools input{width:min(280px,100%)}
.tools output{margin-left:auto;color:var(--muted)}
summary{font-weight:650}
.appendix>summary{display:flex;align-items:center;justify-content:space-between;gap:12px;list-style:none}
.appendix>summary::-webkit-details-marker{display:none}
.sum-actions{display:flex;align-items:center;gap:10px}
.expand-all{border:1px solid #b9c9c2;background:#fff;color:var(--ink);border-radius:6px;padding:4px 10px;font-size:13px;cursor:pointer}
.expand-all:hover{border-color:var(--teal);color:var(--teal)}
.issue>summary{list-style:none;display:grid;grid-template-columns:64px 1fr 22px;gap:12px;padding:14px 17px;align-items:center}
.issue>summary::-webkit-details-marker{display:none}
.issue+.issue,.image+.image{border-top:1px solid var(--line)}
.issue[open]>summary,.issue>summary:hover{background:#eef5f1}
.chev{font-size:20px}
.issue[open] .chev{transform:rotate(180deg)}
.tier{display:inline-block;font-size:12px;text-align:center;color:#36595c;background:#e7f1ed;border-radius:4px;padding:3px 6px;font-weight:650}
.tier.crit{color:var(--sev-crit);background:var(--sev-crit-bg)}
.tier.high{color:var(--sev-high);background:var(--sev-high-bg)}
.tier.medium{color:var(--sev-med);background:var(--sev-med-bg)}
.tier.low,.tier.pass{color:var(--sev-low);background:var(--sev-low-bg)}
.tier.info{color:var(--sev-info);background:var(--sev-info-bg)}
.issue strong{display:block;line-height:1.45}
.issue small{display:block;font-weight:400;font-size:12px;margin-top:3px}
.body{padding:3px 18px 17px}
.evidence{border-left:3px solid #398878;background:#f3f7f4;padding:10px 14px;margin:12px 0}
.evidence b,dt{font-size:13px;color:#365d58}
.evidence p{margin:2px 0}
.evidence a,.chips a,td a{display:inline-block;margin:2px 5px 2px 0}
.evidence a{font-family:Consolas,monospace;font-size:13px}
dl{display:grid;grid-template-columns:72px 1fr;gap:7px 12px}
dt{font-weight:bold}
dd{margin:0}
.image{padding:6px 0}
.image summary{font-size:14px}
.image p{color:var(--muted)}
.image .body{padding-top:6px}
.shot{margin:8px 0;border:1px solid var(--line);border-radius:8px;overflow:hidden;max-width:420px}
.shot img{display:block;width:100%;height:auto}
.mini{margin:8px 0 0;padding-left:18px}
.mini li{margin:5px 0}
.scroll{overflow-x:auto}
table{width:100%;min-width:680px;border-collapse:collapse;font-size:13px}
.nowrap{white-space:nowrap}
td,th{text-align:left;border-bottom:1px solid var(--line);padding:7px;vertical-align:top}
th{white-space:nowrap;color:#3a5957}
thead{background:#edf4f0}
tr:target,.image:target,.issue:target{outline:2px solid #398878;outline-offset:-2px}
footer{padding-top:10px;padding-bottom:30px;color:var(--muted);font-size:13px}
.fine{font-size:13px}
.jump{display:flex;gap:18px;flex-wrap:wrap;margin:12px 0 0}
.jump a{font-weight:650}
[hidden]{display:none!important}
.coverage-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px;margin:10px 0}
.coverage-grid ul{margin:4px 0;padding-left:18px}
.coverage-grid .gap h3{color:var(--sev-high)}
.caveat{margin-top:12px;padding:10px 12px;border-left:3px solid var(--sev-high);background:rgba(200,40,40,.06);font-size:13px}
.coverage-missing{border:2px solid var(--sev-high)}
.synthesis{border-left:4px solid var(--sev-info);background:#fbfcff}
.audit-layout{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(280px,.8fr);gap:18px;align-items:start}
.image-frame{position:relative;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:#fff;margin:0}
.image-frame img{display:block;width:100%;height:auto}
.hotspot{position:absolute;border:4px solid rgba(180,35,24,.92);background:rgba(255,241,240,.18);box-shadow:0 0 0 2px rgba(255,255,255,.88);border-radius:8px}
.hotspot.dashed{border-style:dashed;border-color:rgba(181,71,8,.92);background:transparent}
.hotspot::before{content:attr(data-num);position:absolute;top:-16px;left:-16px;width:34px;height:34px;display:grid;place-items:center;border-radius:50%;background:#b42318;color:#fff;border:3px solid #fff;font-weight:800;font-size:16px}
.hotspot.dashed::before{background:#b54708}
.hotspot::after{content:attr(data-label);position:absolute;left:8px;bottom:8px;max-width:min(230px,calc(100% - 16px));background:rgba(180,35,24,.94);color:#fff;border-radius:6px;padding:6px 8px;font-size:12px;font-weight:700;line-height:1.35}
.audit-list{display:grid;gap:12px}
.audit-item{border:1px solid var(--line);border-radius:8px;padding:12px;background:#fbfcfe}
.audit-item strong{display:block;color:#b42318;margin-bottom:4px}
.action-required{background:#fff1f0;border-color:#f0b8b2}
.rewrite{display:grid;gap:12px}
.copybox{background:#fbfcfe;border:1px solid var(--line);border-radius:8px;padding:14px}
.copybox strong{display:block;color:#344054;margin-bottom:6px}
ol,ul{margin:8px 0 0 20px;padding:0}
li{margin:6px 0}
.source-list a{text-decoration:none}
.source-list a:hover{text-decoration:underline}
@media(max-width:650px){
  .top{gap:6px;padding-block:8px}
  nav{gap:10px;font-size:12px}
  .metric{padding:9px}
  .num{font-size:23px}
  .metrics{gap:5px}
  .issue>summary{grid-template-columns:52px 1fr 14px;gap:8px;padding:12px 8px}
  .panel,.appendix{padding:12px}
  .tools output{margin:0}
  dl{grid-template-columns:55px 1fr}
  .body{padding-inline:12px}
  .audit-layout{grid-template-columns:1fr}
}
@page{size:A4;margin:12mm 12mm 14mm}
@media print{
  body,header,.hero,.metric,.note,.list,.panel,.appendix{background:#fff!important;color:#172e32!important}
  main,.top,footer{max-width:none;padding:0}
  .tools,nav,.chev,.jump,.print,.expand-all,[hidden]{display:none!important}
  .hero,.metric,.panel,.appendix{border:1px solid #aaa}
  .hero .kicker,.hero .product,.hero a,.verdict b{color:#172e32}
  /* 折叠区默认不打印内容：完整报告要求展开复核卡片、图片证据与发现索引 */
  details{display:block!important}
  details>summary{list-style:none;break-after:avoid}
  details:not([open]) > *:not(summary){display:block!important}
  .image,tr{break-inside:avoid}
  .issue>summary{padding:6px;break-after:avoid}
  .issue>.body,.image>.body{padding-top:4px}
  .scroll{overflow:visible}
  table{font-size:10px;min-width:0}
  /* 发现索引：固定列宽，避免“摘要”列被挤成一字一行 */
  #audit table{table-layout:fixed;width:100%}
  #audit thead{display:table-header-group}
  #audit thead th:nth-child(1){width:10%}
  #audit thead th:nth-child(2){width:20%}
  #audit thead th:nth-child(3){width:8%}
  #audit thead th:nth-child(4){width:42%}
  #audit thead th:nth-child(5){width:20%}
  #audit th,#audit td{white-space:normal;word-break:break-word}
  /* 图片证据：打印时保留原图/OCR/状态；逐图发现已在复核清单中完整列出 */
  #gallery .mini{display:none!important}
  .hero{padding:12px}
  .hero h1{font-size:22px}
  .shot{max-width:46%;width:46%;break-inside:avoid}
  .shot img{max-height:120mm;object-fit:contain}
  .audit-layout{grid-template-columns:1fr 1fr}
  a{color:#294e49}
  h2{break-after:avoid}
  h2,h3{break-inside:avoid}
}
"""

SCRIPT = r"""
(function(){
  var q=document.getElementById('query'),sev=document.getElementById('sev');
  var out=document.getElementById('count'),list=document.getElementById('issue-list');
  if(!list)return;
  var items=[].slice.call(list.querySelectorAll('details.issue'));
  var empty=document.getElementById('empty');
  function apply(){
    var term=(q.value||'').trim().toLowerCase(),s=sev.value,n=0;
    items.forEach(function(d){
      var ok=(!term||d.textContent.toLowerCase().indexOf(term)>=0)&&(!s||d.getAttribute('data-sev')===s);
      d.hidden=!ok;if(ok)n++;
    });
    out.textContent='共 '+n+' / '+items.length+' 项';
    if(empty)empty.hidden=n>0;
  }
  q.addEventListener('input',apply);
  sev.addEventListener('change',apply);
  document.getElementById('clear').addEventListener('click',function(){q.value='';sev.value='';apply();});
  apply();
})();

/* 打印完整报告：按钮点击时临时展开所有折叠区，打印对话框关闭后立刻恢复。
   window.print() 在 Chrome/Firefox 中会阻塞到对话框关闭，因此 finally 一定执行，
   不会像 beforeprint/afterprint 那样因反复触发而把「发现索引」留在展开状态。 */
var printOpened=null;
function openForPrint(){
  if(!printOpened)printOpened=[];
  document.querySelectorAll('details:not([open])').forEach(function(d){
    if(printOpened.indexOf(d)<0)printOpened.push(d);
    d.open=true;
  });
}
function restoreAfterPrint(){
  if(!printOpened)return;
  printOpened.forEach(function(d){d.open=false;});
  printOpened=null;
}
function printFullReport(){
  openForPrint();
  try{window.print();}finally{restoreAfterPrint();}
}
/* 浏览器菜单/Ctrl+P 打印时的兜底：beforeprint 可能重复触发，列表只增不清 */
window.addEventListener('beforeprint',openForPrint);
window.addEventListener('afterprint',restoreAfterPrint);

/* 图片证据一键展开/收起（按钮在 <summary> 内，需阻止外层折叠） */
(function(){
  var btn=document.querySelector('[data-gallery-toggle]');
  if(!btn)return;
  btn.addEventListener('click',function(e){
    e.preventDefault();e.stopPropagation();
    var gallery=document.getElementById('gallery');
    if(!gallery)return;
    var expand=btn.getAttribute('data-state')!=='open';
    gallery.open=true;
    gallery.querySelectorAll('details.image').forEach(function(d){d.open=expand;});
    btn.setAttribute('data-state',expand?'open':'closed');
    btn.textContent=expand?'收起全部':'展开全部';
  });
})();
"""


def render_html(data: dict[str, Any], base_dir: Path) -> str:
    meta = data.get("meta") or {}
    overall = data.get("overall") or {}
    level = str(overall.get("level", "INFO")).upper()
    coverage = data.get("coverage") or {}
    if level == "PASS" and coverage.get("complete") is False:
        level = "INCOMPLETE"
    action = overall.get("action", "")
    summary = overall.get("summary", "")

    issues = normalize_issues(as_list(data.get("issues")))
    evidence = collect_evidence(data)

    first_title = (data.get("original_content") or {}).get("title") or ""
    product_line = " · ".join(x for x in (
        str(meta.get("platform") or ""), str(meta.get("content_type") or "")) if x)
    product_name = first_title or str(meta.get("platform") or "合规审查报告")
    scan_id = str(data.get("title") or "").split(" ")[0] or "报告"

    body = [
        render_hero(issues, scan_id, product_name, product_line, level, action),
        render_metrics(issues, evidence),
        render_coverage_note(coverage),
    ]
    if summary:
        body.append(f'<div class="panel"><p>{esc(summary)}</p></div>\n')
    body.append(render_synthesis(data.get("synthesis") or {}, data.get("duplicatesRemoved", 0) or 0))
    body.append(render_review_list(issues))
    body.append(render_image_audit(data.get("image") or {}, base_dir))
    body.append(render_gallery(evidence, base_dir))
    body.append(render_coverage(coverage, data.get("coverage_view")))
    body.append(render_index(as_list(data.get("finding_index"))))
    body.append(render_rewrite(data.get("rewrite") or {}))
    body.append(render_sources(as_list(data.get("sources"))))
    footer = esc(data.get("footer", "本报告由 inGrid 自动生成，仅为运营合规提示，不构成法律意见。"))
    body.append(f'<footer>{footer}</footer>\n')

    return (
        f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(data.get("title", "电商内容合规审查报告"))}</title>
<style>
{STYLE}
</style>
</head>
<body>
<header class="bar">
  <div class="top">
    <span class="logo">inGrid</span>
    <nav aria-label="报告导航">
      <a href="#issues">复核清单</a>
      <a href="#coverage">扫描覆盖</a>
      <a href="#gallery">图片证据</a>
      <a href="#audit">发现索引</a>
    </nav>
    <button type="button" class="print" onclick="printFullReport()">打印完整报告</button>
  </div>
</header>
<main>
"""
        + "".join(body)
        + """
</main>
<script>
"""
        + SCRIPT
        + """
</script>
</body>
</html>
"""
    )


def validate_image_audit(html_text: str) -> dict[str, int]:
    checks = {
        "image_audit_sections": html_text.count("原图审查页：关键侵权点高亮"),
        "embedded_images": html_text.count("data:image/"),
        "hotspots": html_text.count('class="hotspot'),
        "audit_items": html_text.count('class="audit-item'),
    }
    missing = [name for name, count in checks.items() if count < 1]
    if missing:
        details = ", ".join(f"{name}={checks[name]}" for name in sorted(checks))
        raise SystemExit(f"HTML image audit validation failed: missing {', '.join(missing)} ({details})")
    return checks


def validate_coverage(data: dict[str, Any], html_text: str) -> dict[str, int]:
    coverage = data.get("coverage") or {}
    if not coverage:
        raise SystemExit(
            "Coverage validation failed: the report declares no detection coverage. "
            "Add a `coverage` object with `path`, `checked` and `not_checked` before delivering. "
            "A compliance report without a coverage statement gets read as proof of safety."
        )
    missing = [f for f in ("path", "checked", "not_checked") if not coverage.get(f)]
    if missing:
        raise SystemExit(f"Coverage validation failed: missing {', '.join(missing)} in `coverage`.")
    return {
        "checked_items": len(as_list(coverage.get("checked"))),
        "not_checked_items": len(as_list(coverage.get("not_checked"))),
        "caveat_present": int("查不到不等于安全" in html_text or bool(coverage.get("caveat"))),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a compliance review JSON file into HTML.")
    parser.add_argument("input_json", help="Path to the report JSON file")
    parser.add_argument("-o", "--output", help="Output HTML path")
    parser.add_argument(
        "--require-image-audit",
        action="store_true",
        help="Fail if the rendered HTML does not include the source-image audit section, embedded image, hotspots, and audit notes.",
    )
    parser.add_argument(
        "--require-coverage",
        action="store_true",
        help="Fail if the report has no detection-coverage statement (path / checked / not_checked).",
    )
    args = parser.parse_args()

    input_path = Path(args.input_json).resolve()
    data = json.loads(input_path.read_text(encoding="utf-8"))
    output_path = Path(args.output).resolve() if args.output else input_path.with_suffix(".html")
    html_text = render_html(data, input_path.parent)
    if args.require_image_audit:
        checks = validate_image_audit(html_text)
        print(
            "Image audit validation passed: "
            + ", ".join(f"{name}={count}" for name, count in sorted(checks.items()))
        )
    if args.require_coverage:
        cov = validate_coverage(data, html_text)
        print(
            "Coverage validation passed: "
            + ", ".join(f"{name}={count}" for name, count in sorted(cov.items()))
        )
    elif not data.get("coverage"):
        print(
            "Warning: no `coverage` statement in this report; "
            "the HTML will carry a visible 'coverage not declared' banner.",
            file=sys.stderr,
        )
    output_path.write_text(html_text, encoding="utf-8")
    print(f"Wrote HTML report: {output_path}")


if __name__ == "__main__":
    main()
