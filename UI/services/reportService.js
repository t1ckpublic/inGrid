/* Compliance Scanner — report list/detail API (Agent backend). */
(function () {
  'use strict';

  var api = window.CP.api;

  window.CP = window.CP || {};
  window.CP.reportService = {
    getReports: function () {
      return api.get('/api/reports');
    },
    getReportDetail: function (taskId) {
      return api.get('/api/reports/' + encodeURIComponent(taskId));
    },
    deleteReport: function (taskId) {
      return api.del('/api/reports/' + encodeURIComponent(taskId)).then(function () { return true; });
    },
    htmlReportUrl: function (taskId) {
      return '/api/reports/' + encodeURIComponent(taskId) + '/html';
    }
  };
})();
