/* Compliance Scanner 扩展 — 安装标记。
 * 仅注入控制台页面（localhost:8080）：在 <html> 上打标记并广播事件，
 * 前端「新建」页据此检测扩展是否已安装。
 * document_start 时 documentElement 可能尚未创建，需兜底到 DOMContentLoaded
 * （仍早于页面尾部脚本的 init，时序安全）。
 */
(function () {
  function mark() {
    var version = chrome.runtime.getManifest().version;
    document.documentElement.setAttribute('data-cp-extension', version);
    window.dispatchEvent(new CustomEvent('cp-extension-ready', { detail: { version: version } }));
  }
  if (document.documentElement) mark();
  else document.addEventListener('DOMContentLoaded', mark, { once: true });
})();
