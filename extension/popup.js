/* popup：查看/修改后端地址与 API Token（chrome.storage.sync 持久化，background 读取）。 */
(function () {
  'use strict';
  var DEFAULT_BACKEND = 'http://localhost:18271';
  var backend = document.getElementById('backend');
  var token = document.getElementById('token');
  var openApp = document.getElementById('open-app');

  chrome.storage.sync.get(['backendUrl', 'apiToken'], function (data) {
    backend.value = data.backendUrl || DEFAULT_BACKEND;
    token.value = data.apiToken || '';
    openApp.href = backend.value;
  });

  document.getElementById('save').addEventListener('click', function () {
    var url = backend.value.trim().replace(/\/+$/, '');
    if (!/^https?:\/\//.test(url)) {
      backend.style.borderColor = '#ff3434';
      return;
    }
    backend.style.borderColor = '';
    chrome.storage.sync.set({ backendUrl: url, apiToken: token.value.trim() }, function () {
      openApp.href = url;
      var saved = document.getElementById('saved');
      saved.style.visibility = 'visible';
      setTimeout(function () { saved.style.visibility = 'hidden'; }, 2000);
    });
  });
})();
