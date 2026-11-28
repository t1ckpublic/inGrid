/* inGrid — Report detail page controller.
 * 报告页按“复核清单”组织：概览 → 复核清单（可搜索/筛选）→ 扫描覆盖 →
 * 图片证据 → 发现索引；每条发现是一张可展开的卡片。
 */
(function () {
  'use strict';

  var ui = window.CP.ui;
  var reports = window.CP.reportService;

  function el(id) { return ui.byId(id); }

  function t(k) {
    var i18n = window.CP.i18n;
    return (i18n && i18n.t) ? i18n.t(k) : k;
  }

  var taskId = new URLSearchParams(window.location.search).get('id');

  /* ---------- 等级 ---------- */
  var SEV_ORDER = { Critical: 0, High: 1, Medium: 2, Low: 3, Info: 4 };
  var SEV_CLASS = { Critical: 'crit', High: 'high', Medium: 'medium', Low: 'low', Info: 'info' };
  var SEV_LABEL = { Critical: '严重', High: '高', Medium: '中', Low: '低', Info: '提示' };

  function sevClass(s) { return SEV_CLASS[s] || 'info'; }
  function sevLabel(s) { return SEV_LABEL[s] || '提示'; }

  function worst(findings) {
    var best = 'Info';
    (findings || []).forEach(function (f) {
      if (SEV_ORDER[f.severity] !== undefined && SEV_ORDER[f.severity] < SEV_ORDER[best]) best = f.severity;
    });
    return best;
  }

  function sortedFindings(findings) {
    return (findings || []).slice().sort(function (a, b) {
      var x = SEV_ORDER[a.severity] === undefined ? 9 : SEV_ORDER[a.severity];
      var y = SEV_ORDER[b.severity] === undefined ? 9 : SEV_ORDER[b.severity];
      return x - y;
    });
  }

  /* 概览结论：按发现对象给出可执行的核实建议（与参考稿一致，如“建议核实屏幕、处理器和赠礼条件…”） */
  var TOPIC_RULES = [
    ['屏幕', /4K|分辨率|屏幕|1080|护眼/i],
    ['处理器', /i9|i7|酷睿|CPU|处理器|英特尔|Intel Core/i],
    ['赠礼条件', /赠礼|赠品|好礼|礼品|评价|六选二|促销|赠送/i],
    ['资质与认证', /CCC|认证|能效|证书|检测报告|资质/i],
    ['品牌与素材', /商标|品牌|Intel|Adobe|游戏|软件|素材|授权/i],
    ['规格标注', /内存|硬盘|存储|48\+2TB|规格/i],
    ['电池续航', /电池|续航|待机|快充|mAh/i],
    ['比较性表述', /比较|别家|最好|第一|绝对|顶级/i]
  ];

  function adviceFor(level, findings) {
    var pool = (findings || []).filter(function (f) {
      return f.severity === 'Critical' || f.severity === 'High';
    });
    if (!pool.length) pool = findings || [];
    var text = pool.map(function (f) {
      return [f.title, f.description, f.category, (f.categories || []).join(' ')].filter(Boolean).join(' ');
    }).join('\n');
    var topics = TOPIC_RULES.filter(function (rule) { return rule[1].test(text); })
      .map(function (rule) { return rule[0]; }).slice(0, 3);
    if (!topics.length) return levelAction(level);
    var phrase = topics.length > 1
      ? topics.slice(0, -1).join('、') + '和' + topics[topics.length - 1]
      : topics[0];
    if (level === 'Critical' || level === 'High') return '建议核实' + phrase + '，完成复核后再上架。';
    if (level === 'Medium') return '建议核实' + phrase + '后再上架。';
    if (level === 'Low') return '建议优化' + phrase + '，降低被平台压权重的风险。';
    return '未发现规则库内风险；这不代表已核实授权或法律合规。';
  }

  function levelAction(level) {
    if (level === 'Critical' || level === 'High') return '不建议上架：先处理高等级问题，整改后重新审查。';
    if (level === 'Medium') return '暂缓上架：处理中等级问题后可重新评估。';
    if (level === 'Low') return '可上架但建议优化低等级与提示项，降低被平台压权重的风险。';
    return '未发现规则库内风险；这不代表已核实授权或法律合规。';
  }

  /* ---------- 图片 ---------- */
  function imageUrl(p, file) {
    return '/api/products/' + encodeURIComponent(p.id) + '/images/' + encodeURIComponent(file);
  }

  function imageFiles(p) {
    return (p && p.data && p.data.imageFiles) || [];
  }

  function byImageId(list, id) {
    return (list || []).filter(function (x) { return x.imageId === id; })[0];
  }

  var STATUS_LABEL = {
    completed: '已审', failed: '失败', not_configured: '未配置',
    pending: '未完成', running: '进行中', skipped: '跳过', not_needed: '无需审查'
  };

  function statusLabel(item) {
    if (!item) return '未记录';
    return STATUS_LABEL[item.status] || item.status || '未记录';
  }

  /* 图片加载后按真实宽高比切换框型：横图宽框、竖图高框、方图保持默认 */
  function fitThumb(img) {
    var t = img.closest('.thumb');
    if (!t || !img.naturalWidth || !img.naturalHeight) return;
    var ratio = img.naturalWidth / img.naturalHeight;
    t.classList.remove('wide', 'tall');
    if (ratio > 1.3) t.classList.add('wide');
    else if (ratio < 0.77) t.classList.add('tall');
  }

  function fitThumbs(root) {
    var imgs = (root || document).querySelectorAll('.thumb img');
    for (var i = 0; i < imgs.length; i++) {
      (function (img) {
        if (img.complete && img.naturalWidth) fitThumb(img);
        else img.addEventListener('load', function () { fitThumb(img); });
      })(imgs[i]);
    }
  }

  /* 有实际识别内容的 OCR 块（过滤无可读文字的图片，避免显示 unknown 空卡） */
  function visibleOcr(p) {
    return (p.ocr || []).filter(function (o) {
      return (o.text && o.text.trim()) || (o.regions || []).length;
    });
  }

  function ocrImageFile(p, imageId) {
    var files = imageFiles(p);
    var m = /(\d+)\s*$/.exec(imageId || '');
    var idx = m ? parseInt(m[1], 10) - 1 : -1;
    return (idx >= 0 && idx < files.length) ? files[idx] : null;
  }

  function shortTitle(text, limit) {
    var s = String(text || '').trim();
    return s.length > limit ? s.slice(0, limit) + '…' : s;
  }

  var SOURCE_LABEL = { rules: '规则', ocr: '图片文字', vision: '视觉', llm: '语言模型' };

  function sourceLabel(s) {
    return SOURCE_LABEL[s] || s || '';
  }

  /* ---------- 概览 ---------- */
  function heroBlock(opts) {
    var top = (opts.top || []).slice(0, 3);
    var jumps = top.map(function (item) {
      return '<a href="#' + item.anchor + '">查看 ' + ui.esc(shortTitle(item.title, 16)) + '</a>';
    }).join('');
    return '<section class="rd-hero">' +
      '<span class="rd-kicker">商品合规审查　/　' + ui.esc(opts.scanId) + '</span>' +
      '<h1>' + ui.esc(opts.title) + '</h1>' +
      (opts.productLine ? '<p class="rd-product">' + ui.esc(opts.productLine) + '</p>' : '') +
      '<div class="rd-verdict"><b>整体风险：' + ui.esc(sevLabel(opts.level)) + '</b>' + ui.esc(opts.action) + '</div>' +
      (jumps ? '<div class="rd-jump">' + jumps + '</div>' : '') +
      '</section>';
  }

  function metricStrip(findings, products) {
    var counts = { Critical: 0, High: 0, Medium: 0, Low: 0, Info: 0 };
    (findings || []).forEach(function (f) { if (counts[f.severity] !== undefined) counts[f.severity]++; });
    var total = (findings || []).length;
    var cards = '' +
      '<div class="rd-metric"><span class="rd-num">' + total + '</span><small>本报告的复核事项</small></div>' +
      '<div class="rd-metric"><span class="rd-num">' + (counts.Critical + counts.High) + '</span><small>高等级问题 · 优先处理</small></div>' +
      '<div class="rd-metric"><span class="rd-num">' + counts.Medium + '</span><small>中等级问题</small></div>' +
      '<div class="rd-metric"><span class="rd-num">' + (counts.Low + counts.Info) + '</span><small>低等级 / 提示项</small></div>';
    var totalImages = 0, doneImages = 0;
    (products || []).forEach(function (p) {
      imageFiles(p).forEach(function (_, i) {
        var id = 'IMG-' + (i + 1);
        totalImages++;
        var v = byImageId(p.vision, id);
        if (v && v.status === 'completed') doneImages++;
      });
    });
    if (totalImages) {
      cards += '<div class="rd-metric"><span class="rd-num">' + doneImages + ' / ' + totalImages +
        '</span><small>已完成独立视觉审查的图片</small></div>';
    }
    return '<div class="rd-metrics">' + cards + '</div>';
  }

  function coverageNote(coverage) {
    if (!coverage || coverage.complete !== false) return '';
    var warnings = (coverage.warnings || []).slice(0, 3).join('；') || '部分检查未完成';
    return '<div class="rd-note"><b>扫描覆盖有缺口。</b> ' + ui.esc(warnings) +
      '。请补看缺口部分，再决定是否通过。<a href="#rd-coverage">查看扫描覆盖</a></div>';
  }

  /* ---------- 复核清单 ---------- */
  function findingImages(f) {
    if (f.images && f.images.length) return f.images;
    return f.imageId ? [f.imageId] : [];
  }

  function reviewCard(f, index) {
    var id = 'R-' + String(index + 1).padStart(3, '0');
    var sev = f.severity || 'Info';
    var merged = (f.mergedCount || 1) > 1 ? ('已合并 ' + f.mergedCount + ' 条重复发现') : '';
    var categories = (f.categories && f.categories.length) ? f.categories.join(' / ') : f.category;
    var meta = [id, categories, f.source ? ('来源 ' + sourceLabel(f.source)) : '', merged].filter(Boolean).join(' · ');
    var imageLink = findingImages(f).map(function (image) {
      return '<a href="#rd-img-' + ui.esc(String(image).replace('IMG-', '')) + '">' + ui.esc(image) + '</a>';
    }).join('');
    var evidence = f.evidence || f.description || '（未记录具体证据）';
    var body = '<div class="rd-evidence"><b>证据</b><p>' + ui.esc(evidence) + '</p>' + imageLink + '</div><dl>';
    if (f.description && f.description !== evidence) body += '<dt>问题</dt><dd>' + ui.esc(f.description) + '</dd>';
    body += '<dt>处理建议</dt><dd>' + ui.esc(f.recommendation || '请人工复核后整改') + '</dd>';
    if (f.regulation) body += '<dt>法规依据</dt><dd>' + ui.esc(f.regulation) + '</dd>';
    body += '</dl>';
    return '<details class="rd-issue" id="' + id + '" data-sev="' + ui.esc(sev) + '">' +
      '<summary><span class="rd-tier ' + sevClass(sev) + '">' + ui.esc(sevLabel(sev)) + '</span>' +
      '<span class="rd-issue-main"><strong>' + ui.esc(f.title || f.description || '未命名发现') + '</strong>' +
      '<small>' + ui.esc(meta) + '</small></span><span class="rd-chev" aria-hidden="true">⌄</span></summary>' +
      '<div class="rd-body">' + body + '</div></details>';
  }

  function reviewSection(findings) {
    if (!findings.length) {
      return '<section class="rd-panel" id="rd-issues"><h2>复核清单</h2>' +
        '<p>未发现规则库内风险。未发现风险不代表已核实授权或法律合规。</p></section>';
    }
    return '<section id="rd-issues"><h2>复核清单</h2>' +
      '<p class="rd-muted rd-fine">每条可展开查看证据、处理建议与法规依据。编号 R 对应复核事项，“发现索引”中的 F 编号对应原始发现。</p>' +
      '<div class="rd-tools">' +
      '<input id="rd-query" class="input" type="search" placeholder="搜索问题、证据或编号" aria-label="搜索复核事项">' +
      '<select id="rd-sev" class="select" aria-label="按等级筛选"><option value="">全部等级</option>' +
      '<option value="Critical">严重</option><option value="High">高</option>' +
      '<option value="Medium">中</option><option value="Low">低</option><option value="Info">提示</option></select>' +
      '<button id="rd-clear" type="button" class="btn btn-ghost">清除筛选</button>' +
      '<output id="rd-count" aria-live="polite">共 ' + findings.length + ' 项</output></div>' +
      '<div class="rd-list" id="rd-list">' +
      findings.map(reviewCard).join('') + '</div>' +
      '<p id="rd-empty" class="rd-muted" hidden>没有匹配项。可清除筛选或换个关键词。</p></section>';
  }

  function bindReviewTools() {
    var list = el('rd-list');
    if (!list) return;
    var q = el('rd-query'), sev = el('rd-sev'), out = el('rd-count'), empty = el('rd-empty');
    var items = Array.prototype.slice.call(list.querySelectorAll('details.rd-issue'));
    function apply() {
      var term = (q.value || '').trim().toLowerCase(), s = sev.value, n = 0;
      items.forEach(function (d) {
        var ok = (!term || d.textContent.toLowerCase().indexOf(term) >= 0) &&
          (!s || d.getAttribute('data-sev') === s);
        d.hidden = !ok;
        if (ok) n++;
      });
      out.textContent = '共 ' + n + ' / ' + items.length + ' 项';
      if (empty) empty.hidden = n > 0;
    }
    q.addEventListener('input', apply);
    sev.addEventListener('change', apply);
    el('rd-clear').addEventListener('click', function () { q.value = ''; sev.value = ''; apply(); });
    apply();
  }

  /* ---------- 扫描覆盖 ---------- */
  function joinSentences(items) {
    return (items || []).map(function (x) {
      return String(typeof x === 'string' ? x : '').replace(/[。；;]+$/, '');
    }).filter(Boolean).join('；');
  }

  function objectLine(task, products) {
    var page = (products || [])[0] || null;
    if (task.type === 'images') {
      var n = 0;
      (products || []).forEach(function (p) { n += imageFiles(p).length; });
      return '本地上传商品图片 ' + n + ' 张，按同一商品审查。';
    }
    var url = task.target || (page && page.url) || '';
    var id = (/(?:[?&])id=(\d+)/.exec(url) || [])[1];
    var sku = (/(?:[?&])skuId=(\d+)/.exec(url) || [])[1];
    var parts = [];
    if (id) parts.push('商品 ' + id);
    if (sku) parts.push('入口链接含 SKU ' + sku);
    if (!parts.length) parts.push(task.platform ? task.platform + ' 商品页' : '商品页');
    parts.push('复核时按宣称实际对应的版本核验');
    var text = parts.join('。');
    var link = /^https?:\/\//.test(url)
      ? ' <a href="' + ui.esc(url) + '" target="_blank" rel="noopener">商品原页 ↗</a>' : '';
    return text + '。' + link;
  }

  function pathLine(task, coverage) {
    var parts = [coverage.path || '未注明审查路径'];
    parts.push('OCR 使用 RapidOCR PP-OCRv4（中英文）');
    if (task.type === 'unified') parts.push('视觉审查与 LLM + RAG 法规知识库审查');
    var lr = task.llmRules;
    parts.push(lr && lr.status === 'matched' && (lr.matched || []).length
      ? 'LLM 输入规则：' + lr.matched.map(function (m) { return m.name; }).join('、')
      : 'LLM 输入规则使用默认配置');
    return joinSentences(parts) + '。';
  }

  function limitsLine(task, products, coverage) {
    var total = 0, candidates = 0, duplicates = 0, failed = [], excluded = [];
    (products || []).forEach(function (p) {
      var d = p.data || {};
      candidates += Number(d.candidateImages || 0);
      duplicates += Number(d.duplicateImages || 0);
      (d.excludedImages || []).forEach(function (e) {
        excluded.push(e.imageId + '（' + e.reason + '）');
      });
      if (d.excludedUrlImages) excluded.push(d.excludedUrlImages + ' 张平台素材');
      imageFiles(p).forEach(function (_, i) {
        var id = 'IMG-' + (i + 1);
        total++;
        var v = byImageId(p.vision, id);
        if (v && v.status !== 'completed' && v.status !== 'not_needed' && v.status !== 'skipped') {
          failed.push(id + ' 视觉审查未完成（' + (v.message || statusLabel(v)) + '）');
        }
      });
    });
    var parts = [];
    if (total) {
      var detail = total + ' 处图片文字均已送审';
      if (candidates) {
        detail = '页面检出 ' + candidates + ' 张图片，去重与尺寸过滤后保留 ' + total + ' 张送审';
        if (duplicates) detail += '（合并重复 ' + duplicates + ' 张）';
      }
      parts.push(detail);
    }
    if (excluded.length) parts.push('已排除：' + excluded.join('；'));
    parts = parts.concat(failed);
    // 逐图失败已在上面列出，不再重复 IMG-xx 的覆盖警告
    var gaps = (coverage.not_checked || []).filter(function (x) {
      return x && !/^IMG-\d+/.test(String(x));
    });
    if (gaps.length) parts.push('未覆盖：' + joinSentences(gaps));
    (coverage.warnings || []).forEach(function (x) {
      if (!x || /^IMG-\d+/.test(String(x)) || String(x).indexOf('任务未完成') >= 0) return;
      if (gaps.indexOf(x) < 0) parts.push(x);
    });
    return joinSentences(parts) + '。';
  }

  function rulesLine(task) {
    var platform = task.platform || '目标平台';
    return '以本商品的平台（' + platform + '）、类目、销售地区及活动时间核对有效规则；' +
      '发现中引用的法规需先确认适用场景。建议复核商品描述、知识产权、促销评价及产品资质规则，' +
      '记录版本、条款与适用理由。';
  }

  function statsLine(task, findings) {
    var merged = 0;
    (findings || []).forEach(function (f) { merged += (f.mergedCount || 1); });
    var removed = Math.max(0, merged - (findings || []).length);
    var exact = task.duplicatesRemoved || 0;
    var raw = merged + exact;
    return '原报告共 ' + raw + ' 条发现，其中 ' + exact + ' 条重复已合并；' +
      '本版按风险对象再归并 ' + removed + ' 条，最终为 ' + (findings || []).length + ' 项复核事项（含证据不足的线索）。' +
      '复合发现可能关联多张图片或多个类目，关联数不能相加作为风险总数。';
  }

  function coverageSection(coverage, task, products, findings) {
    if (!coverage) return '';
    return '<section class="rd-panel" id="rd-coverage"><h2>扫描覆盖与判定依据</h2>' +
      '<dl class="rd-cover-dl">' +
      '<dt>对象</dt><dd>' + objectLine(task, products) + '</dd>' +
      '<dt>审查路径</dt><dd>' + ui.esc(pathLine(task, coverage)) + '</dd>' +
      '<dt>覆盖限制</dt><dd>' + ui.esc(limitsLine(task, products, coverage)) + '</dd>' +
      '<dt>规则适用</dt><dd>' + ui.esc(rulesLine(task)) + '</dd>' +
      '<dt>统计口径</dt><dd>' + ui.esc(statsLine(task, findings)) + '</dd>' +
      '</dl></section>';
  }

  /* ---------- 图片证据 ---------- */
  function gallerySection(products, allFindings) {
    var blocks = [];
    (products || []).forEach(function (p) {
      imageFiles(p).forEach(function (file, i) {
        var id = 'IMG-' + (i + 1);
        var url = imageUrl(p, file);
        var ocr = byImageId(p.ocr, id);
        var vision = byImageId(p.vision, id);
        var findings = (allFindings || []).filter(function (f) {
          return findingImages(f).indexOf(id) >= 0 && f.productId === p.id;
        });
        blocks.push({ id: id, url: url, ocr: ocr, vision: vision, findings: findings });
      });
    });
    if (!blocks.length) return '';
    var cards = blocks.map(function (b) {
      var items = b.findings.length
        ? '<ul class="rd-mini">' + b.findings.map(function (f) {
            return '<li><span class="rd-tier ' + sevClass(f.severity) + '">' + ui.esc(sevLabel(f.severity)) + '</span> ' + ui.esc(f.title) + '</li>';
          }).join('') + '</ul>'
        : '<p class="rd-muted rd-fine">该图未记录风险；不代表已核实授权或法律合规。</p>';
      return '<details class="rd-image" id="rd-img-' + b.id.replace('IMG-', '') + '">' +
        '<summary><b>' + ui.esc(b.id) + '</b>　OCR ' + ui.esc(statusLabel(b.ocr)) + ' · 视觉 ' + ui.esc(statusLabel(b.vision)) + '</summary>' +
        '<div class="rd-body">' +
        '<figure class="rd-shot"><a href="' + ui.esc(b.url) + '" target="_blank" rel="noopener"><img src="' + ui.esc(b.url) + '" alt="' + ui.esc(b.id) + '" loading="lazy"></a></figure>' +
        '<p class="rd-fine"><b>识别文字：</b>' + ui.esc((b.ocr && b.ocr.text) || '未识别出文字') + '</p>' +
        '<p class="rd-fine"><b>视觉审查：</b>' + ui.esc(statusLabel(b.vision)) +
        (b.vision && b.vision.message ? ' — ' + ui.esc(b.vision.message) : '') + '</p>' + items +
        '</div></details>';
    }).join('');
    return '<details class="rd-panel rd-appendix" id="rd-gallery">' +
      '<summary><span>图片证据与 OCR 记录 · ' + blocks.length + ' 处</span>' +
      '<span class="rd-appendix-actions">' +
      '<button type="button" class="rd-toggle-all" id="rd-gallery-toggle" data-state="closed">展开全部</button>' +
      '<span class="rd-chev" aria-hidden="true">⌄</span></span></summary>' +
      '<p class="rd-fine rd-muted">识别文字保留原用字。点击图片可查看原图。</p>' + cards + '</details>';
  }

  /* 一键展开/收起图片证据里的所有图片 */
  function bindGalleryToggle() {
    var btn = el('rd-gallery-toggle');
    var gallery = el('rd-gallery');
    if (!btn || !gallery) return;
    btn.addEventListener('click', function (e) {
      // 按钮在 <summary> 内：阻止冒泡与默认行为，否则会同时折叠外层
      e.preventDefault();
      e.stopPropagation();
      var expand = btn.getAttribute('data-state') !== 'open';
      gallery.open = true;
      var items = gallery.querySelectorAll('details.rd-image');
      for (var i = 0; i < items.length; i++) items[i].open = expand;
      btn.setAttribute('data-state', expand ? 'open' : 'closed');
      btn.textContent = expand ? '收起全部' : '展开全部';
    });
  }

  /* ---------- 原始发现对照索引（折叠附录，与参考模板一致） ---------- */
  function indexSection(items) {
    if (!items || !items.length) return '';
    var rows = items.map(function (r) {
      var image = r.imageId
        ? '<a href="#rd-img-' + ui.esc(String(r.imageId).replace('IMG-', '')) + '">' + ui.esc(r.imageId) + '</a>' : '';
      var source = [sourceLabel(r.source), image].filter(Boolean).join(' · ') || '—';
      var review = r.review
        ? '<a href="#' + ui.esc(r.review) + '">' + ui.esc(r.review) + '</a>' : '—';
      return '<tr><th scope="row">' + ui.esc(r.number) + '</th>' +
        '<td class="rd-nowrap">' + source + '</td>' +
        '<td><span class="rd-tier ' + sevClass(r.severity) + '">' + ui.esc(sevLabel(r.severity)) + '</span></td>' +
        '<td>' + ui.esc(shortTitle(r.title, 90) || '—') + '</td>' +
        '<td class="rd-nowrap">' + review + '</td></tr>';
    }).join('');
    return '<details class="rd-panel rd-appendix" id="rd-audit">' +
      '<summary><span>原始发现对照索引 · ' + items.length + ' 条</span>' +
      '<span class="rd-chev" aria-hidden="true">⌄</span></summary>' +
      '<p class="rd-fine rd-muted">按原发现顺序编排，发现内容为摘要；等级沿用原扫描。来源列表示检测通道与审查上下文，' +
      '“关联复核事项”指向复核清单中的 R 编号。</p>' +
      '<div class="rd-scroll"><table><thead><tr><th>编号</th><th>来源</th><th>原等级</th>' +
      '<th>原发现摘要</th><th>关联复核事项</th></tr></thead><tbody>' + rows + '</tbody></table></div></details>';
  }

  /* ---------- AI 综合总结 ---------- */
  function synthesisSection(task) {
    var s = task.synthesis;
    if (!s || !s.status) return '';
    var body;
    if (s.status === 'completed') {
      body = '<p>' + ui.esc(s.summary) + '</p>';
      if ((s.keyIssues || []).length) {
        body += '<h3>关键问题</h3><ul>' + s.keyIssues.map(function (x) { return '<li>' + ui.esc(x) + '</li>'; }).join('') + '</ul>';
      }
      if ((s.actions || []).length) {
        body += '<h3>整改行动</h3><ul>' + s.actions.map(function (x) { return '<li>' + ui.esc(x) + '</li>'; }).join('') + '</ul>';
      }
      if (s.model) body += '<p class="rd-muted rd-fine">总结模型：' + ui.esc(s.model) + '</p>';
    } else if (s.status === 'not_configured') {
      body = '<p>未配置语言模型或视觉模型，本次仅使用内置规则库进行文字匹配，没有 AI 综合总结。</p>';
    } else {
      body = '<p>' + ui.esc(s.message || 'AI 综合总结不可用') + '</p><p>下方审查结果仍然有效，请人工阅读。</p>';
    }
    if (task.duplicatesRemoved) {
      body += '<p class="rd-muted rd-fine">跨来源去重：合并同一问题后移除重复条目 ' + ui.esc(task.duplicatesRemoved) + ' 条。</p>';
    }
    return '<section class="rd-panel rd-synthesis"><h2>AI 综合总结</h2>' + body + '</section>';
  }

  /* ---------- 合规改写 ---------- */
  function renderRewrite(rw) {
    if (!rw || (!rw.title && !(rw.bullets || []).length && !rw.description)) return '';
    var html = '<section class="rd-panel"><h2>合规改写版本</h2>';
    if (rw.title) html += '<div class="rd-copybox"><strong>建议标题</strong>' + ui.esc(rw.title) + '</div>';
    if ((rw.bullets || []).length) {
      html += '<div class="rd-copybox"><strong>建议五点</strong><ol>' +
        rw.bullets.map(function (b) { return '<li>' + ui.esc(b) + '</li>'; }).join('') + '</ol></div>';
    }
    if (rw.description) html += '<div class="rd-copybox"><strong>建议产品描述</strong>' + ui.esc(rw.description) + '</div>';
    return html + '</section>';
  }

  /* ---------- 产品详情（沿用原页面） ---------- */
  function renderImages(p) {
    var files = imageFiles(p);
    var html = '<div class="thumb-row">';
    if (files.length) {
      for (var i = 0; i < files.length; i++) {
        html += '<div class="thumb"><img src="' + ui.esc(imageUrl(p, files[i])) + '" alt="product image ' + (i + 1) + '" loading="lazy" style="width:100%;height:100%;object-fit:contain;display:block"></div>';
      }
      return html + '</div>';
    }
    var n = (p.data && p.data.images) || 0;
    if (!n) return '';
    for (var k = 0; k < Math.min(n, 4); k++) {
      html += '<div class="thumb"><i class="ic" data-lucide="image"></i></div>';
    }
    return html + '</div>';
  }

  function renderProductInfo(p) {
    var d = p.data || {};
    var specs = '';
    for (var i = 0; i < (d.specs || []).length; i++) {
      specs += '<div class="kv-item"><span class="kv-key">' + ui.esc(d.specs[i].key) + '</span><span class="kv-val">' + ui.esc(d.specs[i].value) + '</span></div>';
    }
    return '' +
      '<div class="card">' +
      '  <div class="card-head"><div class="stack"><span class="meta">' + t('Product Information') + '</span>' +
      '    <span class="section-title">' + ui.esc(d.name || p.name) + '</span>' +
      '    <span class="subtitle">' + ui.esc(d.brand || '') + ' · ' + ui.esc(d.sku || '') + '</span></div>' +
      '    <div class="flex items-center gap-2">' + ui.statusBadge(p.status) + ui.riskBadge(p.riskLevel) + '</div>' +
      '  </div>' +
      '  <hr class="hr">' +
      '  <div class="kv">' +
      '    <div class="kv-item"><span class="kv-key">' + t('Price') + '</span><span class="kv-val mono num">' + ui.esc(d.price || '—') + '</span></div>' +
      '    <div class="kv-item"><span class="kv-key">' + t('Platform') + '</span><span class="kv-val">' + ui.esc(p.platform || '—') + '</span></div>' +
      '    <div class="kv-item full"><span class="kv-key">' + t('URL') + '</span><span class="kv-val mono">' + ui.esc(p.url) + '</span></div>' +
      '    <div class="kv-item full"><span class="kv-key">' + t('Description') + '</span><span class="kv-val">' + ui.esc(d.description || '') + '</span></div>' +
      '  </div>' +
      '  <div class="summary-strip mt-2">' +
      (d.bullets || []).map(function (b) { return '<span class="tag">' + ui.esc(b) + '</span>'; }).join('') +
      '  </div>' +
      '  ' + (specs ? '<hr class="hr"><div class="kv">' + specs + '</div>' : '') +
      '  <hr class="hr">' + renderImages(p) +
      '</div>';
  }

  function sectionTitle(icon, label) {
    return '<h2 class="section-h mb-2"><i class="ic" data-lucide="' + icon + '"></i>' + label + '</h2>';
  }

  function renderOcr(p) {
    var blocks = visibleOcr(p);
    if (!blocks.length) return '';
    var html = '<div class="ocr-grid">';
    for (var i = 0; i < blocks.length; i++) {
      var o = blocks[i];
      var regions = '';
      for (var j = 0; j < (o.regions || []).length; j++) {
        var r = o.regions[j];
        regions += '<span class="region-chip">' + ui.esc(r.text) + ' <b class="num">' + Math.round((r.confidence || 0) * 100) + '%</b></span>';
      }
      var file = ocrImageFile(p, o.imageId);
      var thumb = file
        ? '<div class="thumb"><img src="' + ui.esc(imageUrl(p, file)) + '" alt="' + ui.esc(o.imageId) + '" loading="lazy" style="width:100%;height:100%;object-fit:contain;display:block"></div>'
        : '<div class="thumb"><i class="ic" data-lucide="scan-line"></i></div>';
      html += '<div class="ocr-card">' + thumb +
        '<div class="ocr-meta"><span>' + ui.esc(o.imageId) + '</span><span>' + ui.esc(o.language) + ' · ' + Math.round((o.confidence || 0) * 100) + '%</span></div>' +
        '<div class="ocr-text">' + ui.esc(o.text) + '</div>' +
        '<div class="summary-strip">' + regions + '</div></div>';
    }
    return html + '</div>';
  }

  /* ---------- 各类型报告 ---------- */
  function renderUnified(detail) {
    var task = detail.task;
    var products = detail.products || [];
    var findings = sortedFindings(detail.findings || []);
    var page = products[0] || null;
    var coverage = task.coverage || {};
    var level = worst(findings);
    var complete = task.status === 'completed' && coverage.complete === true;
    var productName = (page && page.data && page.data.name) || (page && page.name) || task.target || '统一扫描报告';
    var productLine = [task.platform, '统一扫描'].filter(Boolean).join(' · ');

    var html = heroBlock({
      scanId: task.id,
      title: productName,
      productLine: productLine,
      level: level,
      action: adviceFor(level, findings),
      top: findings.filter(function (f) {
        return f.severity === 'Critical' || f.severity === 'High';
      }).slice(0, 3).map(function (f) {
        var idx = findings.indexOf(f) + 1;
        return { anchor: 'R-' + String(idx).padStart(3, '0'), title: f.title };
      })
    });
    html += metricStrip(findings, products);
    html += coverageNote(coverage);
    html += synthesisSection(task);
    html += reviewSection(findings);
    html += coverageSection(coverage, task, products, findings);
    html += gallerySection(products, findings);
    html += indexSection(detail.findingIndex || []);
    if (page && page.rewrite) html += renderRewrite(page.rewrite);
    return html;
  }

  function renderImageReport(detail) {
    var task = detail.task;
    var products = detail.products || [];
    var findings = sortedFindings(detail.findings || []);
    var coverage = task.coverage || {};
    var level = worst(findings);
    var complete = task.status === 'completed' && coverage.complete === true;
    var html = heroBlock({
      scanId: task.id,
      title: task.productName || task.target || '上传图片审查',
      productLine: [task.platform, '本地图片直审'].filter(Boolean).join(' · '),
      level: level,
      action: adviceFor(level, findings),
      top: []
    });
    html += metricStrip(findings, products);
    html += coverageNote(coverage);
    html += reviewSection(findings);
    html += coverageSection(coverage, task, products, findings);
    html += gallerySection(products, findings);
    html += indexSection(detail.findingIndex || []);
    products.forEach(function (p) { if (p.rewrite) html += renderRewrite(p.rewrite); });
    return html;
  }

  function renderExact(detail) {
    var task = detail.task;
    var products = detail.products || [];
    var findings = sortedFindings(detail.findings || []);
    var p = products[0] || null;
    var level = worst(findings);
    var productName = (p && p.data && p.data.name) || (p && p.name) || task.target || '—';
    var html = heroBlock({
      scanId: task.id,
      title: productName,
      productLine: [task.platform, task.target].filter(Boolean).join(' · '),
      level: level,
      action: adviceFor(level, findings),
      top: []
    });
    html += metricStrip(findings, products);
    html += reviewSection(findings);
    var coverage = task.coverage;
    if (coverage) html += coverageSection(coverage, task, products, findings);
    html += gallerySection(products, findings);
    html += indexSection(detail.findingIndex || []);
    if (p && p.rewrite) html += renderRewrite(p.rewrite);
    return html;
  }

  function renderSearch(detail) {
    var task = detail.task;
    var d = task.discovery || {};
    var ss = detail.scanStats || {};
    var fs = detail.findingsStats || {};
    var sev = ['Critical', 'High', 'Medium', 'Low', 'Info'];
    var html = '';
    html += '<div class="card">' +
      '<div class="card-head"><div class="stack"><span class="meta">' + t('Scan Information') + '</span>' +
      '  <span class="section-title">' + ui.esc(task.platform || '') + ' · “' + ui.esc(task.keyword || '') + '”</span></div>' +
      '  ' + ui.statusBadge(task.status) + '</div>' +
      '<hr class="hr">' +
      '<div class="kv">' +
      '  <div class="kv-item"><span class="kv-key">' + t('Scan Type') + '</span><span class="kv-val">' + t('Search') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Platform') + '</span><span class="kv-val">' + ui.esc(task.platform || '—') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Keyword') + '</span><span class="kv-val">' + ui.esc(task.keyword || '—') + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Status') + '</span><span class="kv-val">' + ui.esc(t(task.status)) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('Start Time') + '</span><span class="kv-val">' + ui.fmtTime(task.startedAt) + '</span></div>' +
      '  <div class="kv-item"><span class="kv-key">' + t('End Time') + '</span><span class="kv-val">' + ui.fmtTime(task.finishedAt) + '</span></div>' +
      '</div></div>';

    html += '<hr class="hr"><div class="grid-3">' +
      '<div class="stat-card"><span class="meta">' + t('Search pages') + '</span><span class="metric-value num">' + (d.searchPages || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Discovered') + '</span><span class="metric-value num">' + (d.productsDiscovered || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Duplicates / Invalid') + '</span><span class="metric-value num">' + (d.duplicates || 0) + ' / ' + (d.invalidResults || 0) + '</span></div>' +
      '</div>';

    html += '<hr class="hr"><div class="grid-3">' +
      '<div class="stat-card"><span class="meta">' + t('Completed') + '</span><span class="metric-value num">' + (ss.completed || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Scanning') + '</span><span class="metric-value num">' + (ss.scanning || 0) + '</span></div>' +
      '<div class="stat-card"><span class="meta">' + t('Pending / Failed') + '</span><span class="metric-value num">' + (ss.pending || 0) + ' / ' + (ss.failed || 0) + '</span></div>' +
      '</div>';

    html += '<hr class="hr">' + sectionTitle('shield-alert', t('Findings by Severity'));
    var chips = '';
    for (var s = 0; s < sev.length; s++) {
      chips += '<span class="badge ' + (sev[s] === 'Critical' ? 'badge-crit' : sev[s] === 'High' ? 'badge-high' : sev[s] === 'Medium' ? 'badge-med' : sev[s] === 'Low' ? 'badge-low' : 'badge-sevinfo') + '">' + t(sev[s]) + ' <b class="num">' + (fs[sev[s]] || 0) + '</b></span>';
    }
    html += '<div class="summary-strip">' + chips + '</div>';

    html += '<hr class="hr">' + sectionTitle('package', t('Discovered Products'));
    var rows = '';
    for (var i = 0; i < detail.products.length; i++) {
      var p = detail.products[i];
      rows += '<tr class="row-link" data-prod="' + ui.esc(p.id) + '">' +
        '<td><div class="cell-main"><span class="cell-title">' + ui.esc(p.name) + '</span><span class="cell-sub mono">' + ui.esc(p.id) + '</span></div></td>' +
        '<td class="mono"><span class="truncate" style="max-width:220px;display:inline-block">' + ui.esc(p.url) + '</span></td>' +
        '<td>' + ui.statusBadge(p.status) + '</td>' +
        '<td>' + ui.riskBadge(p.riskLevel) + '</td>' +
        '<td class="num">' + (p.findingCount || 0) + '</td>' +
        '</tr>';
    }
    html += '<div class="table-wrap"><table class="table"><thead><tr><th>' + t('Product') + '</th><th>' + t('URL') + '</th><th>' + t('Status') + '</th><th>' + t('Risk') + '</th><th>' + t('Findings') + '</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
    return html;
  }

  /* ---------- 打印：临时展开折叠区，打印后恢复 ---------- */
  var printOpened = null;
  function openDetailsForPrint() {
    if (!printOpened) printOpened = [];
    var nodes = document.querySelectorAll('details:not([open])');
    for (var i = 0; i < nodes.length; i++) {
      if (printOpened.indexOf(nodes[i]) < 0) printOpened.push(nodes[i]);
      nodes[i].open = true;
    }
  }
  function restoreDetailsAfterPrint() {
    if (!printOpened) return;
    printOpened.forEach(function (d) { d.open = false; });
    printOpened = null;
  }
  window.addEventListener('beforeprint', openDetailsForPrint);
  window.addEventListener('afterprint', restoreDetailsAfterPrint);

  /* ---------- product detail view ---------- */
  async function showProduct(productId) {
    var detail = await reports.getReportDetail(taskId);
    var p = null;
    for (var i = 0; i < detail.products.length; i++) {
      if (detail.products[i].id === productId) { p = detail.products[i]; break; }
    }
    if (!p) return;
    var findings = detail.findings.filter(function (f) { return f.productId === productId; });
    el('report-view').classList.add('hidden');
    var pv = el('product-view');
    pv.classList.remove('hidden');
    el('product-body').innerHTML = renderProductInfo(p) +
      (visibleOcr(p).length ? '<hr class="hr">' + sectionTitle('scan-line', 'OCR Results') + renderOcr(p) : '') +
      '<hr class="hr">' + sectionTitle('shield-alert', 'Findings') + reviewSection(sortedFindings(findings)) +
      (p.rewrite ? '<hr class="hr">' + renderRewrite(p.rewrite) : '');
    ui.refreshIcons();
    fitThumbs(el('product-body'));
    bindReviewTools();
    window.scrollTo(0, 0);
  }

  function showReport() {
    el('product-view').classList.add('hidden');
    el('report-view').classList.remove('hidden');
    window.scrollTo(0, 0);
  }

  async function init() {
    ui.setActiveNav('reports');
    el('back-reports').addEventListener('click', function () { window.location.href = 'reports.html'; });
    el('back-report').addEventListener('click', showReport);

    if (!taskId) {
      el('report-view').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="file-text"></i><span>Select a report from the Reports page</span></div>';
      return;
    }

    el('report-view').innerHTML = '<div class="empty" role="status"><span class="spinner"></span><span>' + t('Loading report…') + '</span></div>';
    var detail;
    try { detail = await reports.getReportDetail(taskId); }
    catch (err) {
      el('report-view').innerHTML = '<div class="empty" role="alert"><span>' + t('Failed to load report') + ': ' + ui.esc(err.message) + '</span><a class="btn btn-secondary" href="">' + t('Reload') + '</a></div>';
      return;
    }
    if (!detail) {
      el('report-view').innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="file-x"></i><span>Report not found</span></div>';
      return;
    }

    var htmlBtn = el('html-report');
    if (htmlBtn) {
      htmlBtn.href = reports.htmlReportUrl(taskId);
      htmlBtn.classList.remove('hidden');
    }

    el('report-view').innerHTML = detail.task.type === 'images'
      ? renderImageReport(detail)
      : detail.task.type === 'unified'
        ? renderUnified(detail)
        : (detail.task.type === 'exact' ? renderExact(detail) : renderSearch(detail));
    ui.refreshIcons();
    fitThumbs(el('report-view'));
    bindReviewTools();
    bindGalleryToggle();

    el('report-view').addEventListener('click', function (e) {
      var row = e.target.closest('[data-prod]');
      if (row) showProduct(row.getAttribute('data-prod'));
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
