# 程序修改

## 1. 图片去重（`Agent/app/pipeline/fetch.py`）

### 问题
扒取的图片都是同一张（商品图的第一张）。

### 根因
Amazon 商品页的 `data-a-dynamic-image` 会为**同一张图**列出多个分辨率 URL，例如：

```
https://…/71x.jpg._AC_UL320_.jpg
https://…/71x.jpg._SL1500_.jpg
https://…/71x.jpg._SX466_.jpg
```

这些 URL 指向同一张图的不同尺寸。原实现只做简单去重（按完整 URL），因此被当成多张不同图片，且前几张最终都落到同一张首图。

### 修复
新增尺寸标记折叠 + canonical key 去重：

```python
_AMAZON_SIZE = re.compile(r"\._[^./]+_\.(jpg|jpeg|png|webp)$", re.I)

def _image_key(url: str) -> str:
    clean = url.split("?")[0].split("#")[0]
    return _AMAZON_SIZE.sub(r".\1", clean)
```

`_push_image` 维护 `self._image_keys: set[str]`，key 相同即跳过。由于 `_handle_img` 已按像素面积从大到小排序，**第一次保留的即最大分辨率**。

### 验证
容器内：
```
>>> _image_key('https://x.com/img._AC_UL320_.jpg')
'https://x.com/img.jpg'
```
尺寸标记被正确折叠，同图多分辨率合并为同一 key。

---

## 2. LLM 对话独立化（`Agent/app/pipeline/llm.py`）

### 问题
扫描任务的 LLM 对话应是独立的，而不是所有任务占据一个上下文。

### 结论
代码审查确认当前实现**本身就是无状态**的：

- `chat(messages, …)` 每次调用只把调用方传入的 `messages` 放入请求体，从不维护模块级 `history / conversation / session`。
- `adjudicate_findings` / `llm_review` / `rewrite_listing` 三个调用点都在函数内部构建**全新的** `messages` 列表，不存在跨商品 / 跨任务复用历史。

### 加固
在 `chat()` docstring 中显式记录该无状态契约，防止未来重构引入共享上下文回归：

```
无状态保证：每次调用都是独立的 stateless HTTP 请求，绝不维护或复用跨
商品 / 跨任务的对话历史。所有调用方（adjudicate_findings / llm_review /
rewrite_listing）每次传入全新 messages，避免不同扫描任务共享同一上下文。
```
