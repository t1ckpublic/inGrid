# 关于扫描
1. 实现并行多任务扫描功能
2. 貌似扒取的图片都是同一张，都是商品图的第一张
3. 并没有扒取类似于Amazon的“生产商提供信息”部分的图片
4. 依旧出现如下问题
   - 对于网页内容提取需进一步完善，避免提取到代码或非商品内容
   ```
      敏感词命中：Xbox
      IP / Trademark
      High
      Needs review
      标题将“XBOX”用作产品名称，未使用“compatible with”等限定，存在假冒官方或未授权使用微软商标的风险。

      XBOX Wireless Gaming Controller |…
      Regulation
      Trademark / IP policy — unauthorized brand reference
      Source
      product_title
      Recommendation
      核实商品是否为Xbox官方/授权产品；若无授权，应改为兼容性描述，如“Controller compatible with Xbox”，并避免直接使用XBOX作为商品名称。

      问题：店家是 Xbox 品牌旗舰店，但是却又命中了敏感词Xbox
      修复：应核实店家是否是官方，或店家介绍图片中显露出了Xbox授权
   ```

   ```
      商品文案中混入HTML/CSS/JS源代码、URL及CSRF令牌等非商品内容，违反Amazon对HTML标签、外部链接等技术内容的相关限制，可能被平台过滤或影响
      Platform policy
      Medium
      Open
      商品文案中混入HTML/CSS/JS源代码、URL及CSRF令牌等非商品内容，违反Amazon对HTML标签、外部链接等技术内容的相关限制，可能被平台过滤或影响页面展示。

      page_text 中大量技术代码，如 “#leftCol { width:31.9%; } ... data.amazon.com ... csrfToken”
      Regulation
      platform-policies.md · Amazon > 产品描述与五点描述
      Source
      llm
      Recommendation
      删除page_text中所有源代码、URL、令牌和脚本，仅保留合规的商品文字描述；检查数据采集流程，防止页面技术代码混入文案。

      问题：并非商品文案出现
      修复：应核实是网页结构代码还是确实的文本
   ```

   ```
      该句属于Amazon五点描述中禁止的“See description below”类引导词，不能用于引导买家查看其他描述位置。
      Platform policy
      Medium
      Open
      该句属于Amazon五点描述中禁止的“See description below”类引导词，不能用于引导买家查看其他描述位置。

      五点描述末句 “查看更多商品信息”
      Regulation
      platform-policies.md · Amazon > 产品描述与五点描述
      Source
      llm
      Recommendation
      删除该句，确保五点描述仅包含产品特性、功能和卖点。

      问题：这确实是五点描述中的部分，但这几个字是按钮！用途是跳转到下方的商品信息
      修复：不要光匹配文本，要检查这是个什么元素
   ```

# 关于报告
1. AI审核修改意见前应当有一个`<hr class="hr">`分隔线，用于区分Findings

# 关于设置
1. i18n应继续完善，存在大量英文未翻译

---

---
# 大体修改方向
1. 修改上述问题
2. 工作留痕，将修改报告存入根目录下的`.traces/`文件夹中，形式例如`.traces/20261002-xxx/修改了什么建立什么文件夹`
   - 例如分为agent提示词修改、程序修改、功能新增等