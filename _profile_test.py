import sys
import time

sys.path.insert(0, "Agent")
from app.pipeline import fetch, review, rewrite

html = open("UI/demo/product.html", encoding="utf-8").read()
data = fetch.extract_product(html, "http://ui/demo/product.html")
prod = {"id": "TEST", "data": data, "ocr": [
    {"imageId": "IMG-1", "text": "BEST #1 Wireless Charger Pro · Cures insomnia & anxiety · iPhone compatible - Apple style · 100% Guaranteed - FDA APPROVED", "language": "en", "confidence": 0.97, "regions": []},
    {"imageId": "IMG-2", "text": "Wireless Charger Pro - 最好用 第一名 · 治疗失眠 根治焦虑 · 微信下单更优惠 好评返现 · BUY 2 GET 1 FREE - TODAY ONLY", "language": "zh", "confidence": 0.96, "regions": []},
]}

t0 = time.time()
findings = review.review_product(prod, "Amazon", {"llm": {}}, lambda: "F-1")
t1 = time.time()
print("review_product: %.2fs -> %d findings" % (t1 - t0, len(findings)))

t2 = time.time()
rw = rewrite.build_rewrite(prod["data"], findings, "Amazon", {"llm": {}})
t3 = time.time()
print("build_rewrite: %.2fs -> engine=%s" % (t3 - t2, rw["engine"]))
