/* inGrid 扩展 — 安装标记。
 * 仅注入本地控制台页面（localhost / 127.0.0.1，端口不限——匹配模式不写端口即
 * 等价于任意端口），在 <html> 上打标记并广播事件，前端「新建」页据此检测扩展是否已安装。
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
