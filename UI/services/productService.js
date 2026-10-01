/* Compliance Scanner — product-level read API (Agent backend). */
(function () {
  'use strict';

  var api = window.CP.api;

  window.CP = window.CP || {};
  window.CP.productService = {
    getProduct: function (productId) {
      return api.get('/api/products/' + encodeURIComponent(productId));
    },
    getProductData: function (productId) {
      return api.get('/api/products/' + encodeURIComponent(productId)).then(function (p) {
        return p ? p.data : null;
      });
    },
    getOcr: function (productId) {
      return api.get('/api/products/' + encodeURIComponent(productId) + '/ocr');
    },
    getFindings: function (productId) {
      return api.get('/api/products/' + encodeURIComponent(productId) + '/findings');
    },
    getFinding: function (findingId) {
      return api.get('/api/findings/' + encodeURIComponent(findingId));
    }
  };
})();
