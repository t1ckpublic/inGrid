/* inGrid — 仪表盘布局引擎（Improvement.md 2.1）。
 * 职责：网格渲染、编辑模式（拖拽排序 / 尺寸调整 / 增删 / 恢复默认）、
 * 布局持久化（/api/dashboard/layout，按用户隔离）、组件配置弹窗、响应式降级。
 * 组件自身的取数与渲染在各自文件里，布局引擎不感知业务。
 */
(function () {
  'use strict';

  var ui, api, t, dash;
  var state = {
    layout: null,      // [{id,w,h,config}]
    editing: false,
    timers: [],        // 组件自动刷新定时器
    mounted: [],       // [{id, ctx}] 便于 unmount
    saveTimer: null
  };

  function el(id) { return document.getElementById(id); }
  function gridEl() { return el('dash-grid'); }

  /* ---------------- 布局读写 ---------------- */

  function defaultLayout() {
    return dash.all().map(function (def) {
      return { id: def.id, w: def.size.w, h: def.size.h, config: {} };
    });
  }

  function sanitize(layout) {
    /* 去掉已注销的组件；补全缺失字段；钳制尺寸 */
    var out = [];
    (layout && layout.widgets || []).forEach(function (w) {
      var def = dash.get(w.id);
      if (!def) return;
      out.push({
        id: w.id,
        w: Math.min(def.max.w, Math.max(def.min.w, w.w || def.size.w)),
        h: Math.min(def.max.h, Math.max(def.min.h, w.h || def.size.h)),
        config: (w.config && typeof w.config === 'object') ? w.config : {}
      });
    });
    return out;
  }

  function load() {
    return api.get('/api/dashboard/layout').then(function (res) {
      state.layout = res && res.layout ? sanitize(res.layout) : defaultLayout();
    }).catch(function () {
      state.layout = defaultLayout();
    });
  }

  function persist() {
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(function () {
      api.put('/api/dashboard/layout', { layout: { widgets: state.layout } })
        .catch(function (e) { ui.toast(e.message); });
    }, 400);
  }

  /* ---------------- 渲染 ---------------- */

  function clearMounted() {
    state.timers.forEach(clearInterval);
    state.timers = [];
    state.mounted.forEach(function (m) {
      var def = dash.get(m.id);
      if (def && def.unmount) { try { def.unmount(m.ctx); } catch (e) {} }
    });
    state.mounted = [];
  }

  function render() {
    clearMounted();
    var grid = gridEl();
    grid.innerHTML = '';
    state.layout.forEach(function (item, index) {
      var def = dash.get(item.id);
      if (!def) return;
      var frame = document.createElement('section');
      frame.className = 'dash-widget' + (state.editing ? ' editing' : '');
      frame.setAttribute('data-wid', item.id);
      frame.setAttribute('data-index', String(index));
      frame.style.gridColumn = 'span ' + item.w;
      frame.style.gridRow = 'span ' + item.h;

      var head = document.createElement('header');
      head.className = 'dw-head';
      head.innerHTML =
        '<div class="stack dw-title">' +
        '<span class="meta">' + ui.esc(t(def.title)) + '</span>' +
        '<span class="section-title">' + ui.esc(t(def.sub || '')) + '</span></div>' +
        '<div class="dw-head-extra"></div>' +
        '<div class="dw-tools">' +
          (def.configSchema && def.configSchema.length
            ? '<button type="button" class="icon-btn dw-config" title="' + ui.esc(t('Widget settings')) + '"><i class="ic ic-sm" data-lucide="sliders-horizontal"></i></button>'
            : '') +
          '<button type="button" class="icon-btn dw-remove" title="' + ui.esc(t('Remove widget')) + '"><i class="ic ic-sm" data-lucide="x"></i></button>' +
          '<span class="dw-drag" title="' + ui.esc(t('Drag to move')) + '"><i class="ic ic-sm" data-lucide="grip-vertical"></i></span>' +
        '</div>';
      frame.appendChild(head);

      var body = document.createElement('div');
      body.className = 'dw-body';
      frame.appendChild(body);

      var grip = document.createElement('span');
      grip.className = 'dw-resize';
      grip.innerHTML = '<i class="ic ic-sm" data-lucide="move-diagonal-2"></i>';
      frame.appendChild(grip);

      var badge = document.createElement('span');
      badge.className = 'dw-size-badge';
      badge.hidden = true;
      frame.appendChild(badge);

      grid.appendChild(frame);
      mountWidget(def, item, frame, body, head.querySelector('.dw-head-extra'));
    });
    if (state.editing) renderAddTile();
    ui.refreshIcons();
  }

  function mountWidget(def, item, frame, body, headExtra) {
    var ctx = {
      id: item.id,
      config: item.config,
      frame: frame, body: body, head: headExtra,
      api: api, ui: ui, t: t,
      updateConfig: function (patch) {
        for (var k in patch) item.config[k] = patch[k];
        persist();
      },
      setAutoRefresh: function (seconds, fn) {
        if (!seconds || seconds < 2) return;
        state.timers.push(setInterval(fn, seconds * 1000));
      }
    };
    try {
      def.mount(body, ctx);
    } catch (e) {
      body.innerHTML = '<div class="empty" role="alert"><span>' + ui.esc(String(e && e.message || e)) + '</span></div>';
    }
    state.mounted.push({ id: item.id, ctx: ctx });
    bindEditControls(def, item, frame);
  }

  /* ---------------- 编辑模式交互 ---------------- */

  function bindEditControls(def, item, frame) {
    var removeBtn = frame.querySelector('.dw-remove');
    var configBtn = frame.querySelector('.dw-config');
    var grip = frame.querySelector('.dw-resize');
    if (removeBtn) removeBtn.addEventListener('click', function () {
      state.layout = state.layout.filter(function (w) { return w !== item; });
      persist();
      render();
    });
    if (configBtn) configBtn.addEventListener('click', function () { openConfigDialog(def, item); });
    if (grip) grip.addEventListener('pointerdown', function (e) { startResize(e, def, item, frame); });

    frame.draggable = state.editing;
    var handle = frame.querySelector('.dw-drag');
    if (handle) {
      handle.addEventListener('pointerdown', function () { frame.draggable = state.editing; });
    }
    frame.addEventListener('dragstart', function (e) {
      if (!state.editing) { e.preventDefault(); return; }
      e.dataTransfer.setData('text/plain', String(state.layout.indexOf(item)));
      e.dataTransfer.effectAllowed = 'move';
      frame.classList.add('dragging');
    });
    frame.addEventListener('dragend', function () { frame.classList.remove('dragging'); });
  }

  function startResize(e, def, item, frame) {
    if (!state.editing) return;
    e.preventDefault();
    e.stopPropagation();
    var grid = gridEl();
    var cs = getComputedStyle(grid);
    var rect = grid.getBoundingClientRect();
    var colGap = parseFloat(cs.columnGap) || 16;
    var rowGap = parseFloat(cs.rowGap) || 16;
    /* 12 列固定；列宽/行高从真实计算样式推导，避免 gap 变化后拖拽比例失真 */
    var colW = (rect.width - colGap * 11) / 12;
    var rowStep = (parseFloat(cs.gridAutoRows) || 100) + rowGap;
    var startX = e.clientX, startY = e.clientY;
    var w0 = item.w, h0 = item.h;
    var badge = frame.querySelector('.dw-size-badge');
    frame.classList.add('resizing');
    if (badge) {
      badge.hidden = false;
      badge.textContent = item.w + ' × ' + item.h;
    }

    function onMove(ev) {
      var dw = Math.round((ev.clientX - startX) / colW);
      var dh = Math.round((ev.clientY - startY) / rowStep);
      item.w = Math.min(def.max.w, Math.max(def.min.w, w0 + dw));
      item.h = Math.min(def.max.h, Math.max(def.min.h, h0 + dh));
      frame.style.gridColumn = 'span ' + item.w;
      frame.style.gridRow = 'span ' + item.h;
      if (badge) badge.textContent = item.w + ' × ' + item.h;
    }
    function onUp() {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      frame.classList.remove('resizing');
      if (badge) badge.hidden = true;
      persist();
      render();   // 尺寸变化后组件按新容器重绘（图表类依赖容器宽高）
    }
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }

  function bindGridDnD() {
    var grid = gridEl();
    var hint = null;
    function setHint(node) {
      if (hint === node) return;
      if (hint) hint.classList.remove('drop-hint');
      hint = node;
      if (hint) hint.classList.add('drop-hint');
    }
    grid.addEventListener('dragover', function (e) {
      if (!state.editing) return;
      e.preventDefault();
      var over = e.target.closest('.dash-widget');
      var dragging = grid.querySelector('.dragging');
      if (!dragging || !over || over === dragging) return;
      setHint(over);
      var rect = over.getBoundingClientRect();
      var before = (e.clientX - rect.left) < rect.width / 2;
      grid.insertBefore(dragging, before ? over : over.nextSibling);
    });
    grid.addEventListener('dragleave', function (e) {
      if (e.target === grid) setHint(null);
    });
    grid.addEventListener('drop', function (e) {
      if (!state.editing) return;
      e.preventDefault();
      setHint(null);
      /* 依据 DOM 顺序重建 layout 顺序 */
      var order = [];
      grid.querySelectorAll('.dash-widget[data-wid]').forEach(function (f) {
        order.push(f.getAttribute('data-wid'));
      });
      state.layout.sort(function (a, b) { return order.indexOf(a.id) - order.indexOf(b.id); });
      persist();
      render();
    });
  }

  function renderAddTile() {
    var placed = {};
    state.layout.forEach(function (w) { placed[w.id] = true; });
    var available = dash.all().filter(function (def) { return !placed[def.id]; });
    var grid = gridEl();
    var tile = document.createElement('div');
    tile.className = 'dash-add-tile';
    tile.style.gridColumn = 'span 4';
    if (!available.length) {
      tile.innerHTML = '<div class="empty"><i class="ic ic-lg" data-lucide="layout-grid"></i><span>' +
        ui.esc(t('All widgets are on the dashboard')) + '</span></div>';
    } else {
      tile.innerHTML = '<span class="meta">' + ui.esc(t('Add widget')) + '</span>' +
        available.map(function (def) {
          return '<button type="button" class="btn btn-secondary" data-add="' + ui.esc(def.id) + '">' +
            '<i class="ic ic-sm" data-lucide="' + ui.esc(def.icon || 'layout-grid') + '"></i> ' + ui.esc(t(def.title)) + '</button>';
        }).join('');
      tile.addEventListener('click', function (e) {
        var btn = e.target.closest('[data-add]');
        if (!btn) return;
        var def = dash.get(btn.getAttribute('data-add'));
        state.layout.push({ id: def.id, w: def.size.w, h: def.size.h, config: {} });
        persist();
        render();
      });
    }
    grid.appendChild(tile);
  }

  /* ---------------- 组件配置弹窗 ---------------- */

  function openConfigDialog(def, item) {
    var schema = def.configSchema || [];
    if (!schema.length) return;
    var mask = document.createElement('div');
    mask.className = 'dialog-mask';
    var fields = schema.map(function (f) {
      var current = item.config[f.key] != null ? item.config[f.key] : f.default;
      var options = typeof f.options === 'function' ? f.options() : f.options;
      var input;
      if (f.type === 'select') {
        input = '<select class="input" data-cfg="' + ui.esc(f.key) + '">' +
          options.map(function (o) {
            return '<option value="' + ui.esc(o.v) + '"' + (String(current) === String(o.v) ? ' selected' : '') + '>' + ui.esc(t(o.l)) + '</option>';
          }).join('') + '</select>';
      } else {
        input = '<input class="input" type="number" data-cfg="' + ui.esc(f.key) + '" value="' + ui.esc(current) + '"' +
          (f.min != null ? ' min="' + f.min + '"' : '') + (f.max != null ? ' max="' + f.max + '"' : '') + '>';
      }
      return '<div class="field"><label class="label">' + ui.esc(t(f.label)) + '</label>' + input + '</div>';
    }).join('');
    mask.innerHTML =
      '<div class="dialog" role="dialog" aria-modal="true">' +
      '<div class="card-head"><span class="section-title">' + ui.esc(t(def.title)) + ' · ' + ui.esc(t('Widget settings')) + '</span></div>' +
      fields +
      '<div class="row-actions"><button type="button" class="btn btn-ghost" data-x="cancel">' + ui.esc(t('Cancel')) + '</button>' +
      '<button type="button" class="btn btn-primary" data-x="ok">' + ui.esc(t('Save')) + '</button></div></div>';
    document.body.appendChild(mask);
    function close() { mask.remove(); }
    mask.addEventListener('click', function (e) { if (e.target === mask) close(); });
    mask.querySelector('[data-x="cancel"]').addEventListener('click', close);
    mask.querySelector('[data-x="ok"]').addEventListener('click', function () {
      mask.querySelectorAll('[data-cfg]').forEach(function (input) {
        item.config[input.getAttribute('data-cfg')] = input.value;
      });
      close();
      persist();
      render();
    });
  }

  /* ---------------- 编辑开关 / 恢复默认 ---------------- */

  function setEditing(on) {
    if (on && window.innerWidth < 900) {
      ui.toast(t('Layout editing needs a wider screen'));
      return;
    }
    state.editing = on;
    document.body.classList.toggle('dash-editing', on);
    el('dash-edit').innerHTML = on
      ? '<i class="ic ic-sm" data-lucide="check"></i> <span>' + ui.esc(t('Done')) + '</span>'
      : '<i class="ic ic-sm" data-lucide="layout-dashboard"></i> <span>' + ui.esc(t('Customize')) + '</span>';
    el('dash-reset').classList.toggle('hidden', !on);
    ui.refreshIcons();
    render();
  }

  function resetDefault() {
    api.del('/api/dashboard/layout').catch(function () {});
    state.layout = defaultLayout();
    render();
    ui.toast(t('Default layout restored'));
  }

  /* ---------------- 启动 ---------------- */

  function init() {
    ui = window.CP.ui; api = window.CP.api; dash = window.CP.dash;
    t = function (k) { return window.CP.i18n ? window.CP.i18n.t(k) : k; };
    ui.setActiveNav('dashboard');
    bindGridDnD();
    el('dash-edit').addEventListener('click', function () { setEditing(!state.editing); });
    el('dash-reset').addEventListener('click', resetDefault);
    load().then(render);
    window.addEventListener('pagehide', function () { state.timers.forEach(clearInterval); state.timers = []; });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
