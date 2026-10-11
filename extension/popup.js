/* popup：查看/修改后端地址（chrome.storage.sync 持久化，background 读取）。 */
(function () {
  'use strict';
  var DEFAULT_BACKEND = 'http://localhost:18271';
  var input = document.getElementById('backend');
  var openApp = document.getElementById('open-app');

  chrome.storage.sync.get('backendUrl', function (data) {
    var base = data.backendUrl || DEFAULT_BACKEND;
    input.value = base;
    openApp.href = base;
  });

  document.getElementById('save').addEventListener('click', function () {
    var url = input.value.trim().replace(/\/+$/, '');
    if (!/^https?:\/\//.test(url)) {
      input.style.borderColor = '#ff3434';
      return;
    }
    chrome.storage.sync.set({ backendUrl: url }, function () {
      openApp.href = url;
      input.style.borderColor = '';
      var saved = document.getElementById('saved');
      saved.style.visibility = 'visible';
      setTimeout(function () { saved.style.visibility = 'hidden'; }, 2000);
    });
  });
})();
