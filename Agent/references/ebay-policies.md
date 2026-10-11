# eBay 二手 / 翻新商品与知识产权专项政策

> 用途：eBay 是二手交易平台，商品成色词（used / refurbished 等）与品牌词命中**不等于违规**。
> 本文件为审查器提供判定边界：先区分「成色描述」「正当品牌使用」「假货/侵权」三类情形，再定级。
> 来源：eBay Seller Center、eBay Help（Counterfeit policy id=4276、Intellectual property / VeRO policy id=4349），调研日期 2026-10-11。

## 商品成色体系（Condition）

eBay 官方成色等级为合法销售状态，以下词汇出现在标题/描述中**不构成违规**，仅表示商品非全新：

```
合法成色词（🟢 不违规）：
  Used / Pre-owned / Second-hand / Open Box / Like New
  For parts or not working（配件机/故障机，如实标注即合法）
  Excellent / Very Good / Good / Acceptable（成色分级形容词）
  Certified Refurbished / Excellent - Refurbished
  Very Good - Refurbished / Good - Refurbished
```

**判定要点：**
- 成色词单独出现 → 不违规，不得定级。
- 二手/翻新商品**必须如实标注成色**：把明显二手的商品标为 New / Brand New → 🔴 HIGH（虚假商品状态）。
- 未加入 eBay Refurbished 计划的卖家不得使用 Certified / Excellent / Very Good / Good Refurbished 成色，
  甚至不得在文案中自称 refurbished / repaired / restored（只能标 Used）→ 命中此情形定 🟡 MEDIUM。

## eBay Refurbished 计划（卖家资质）

四级成色：Certified（厂商或授权商直出，两年保修）/ Excellent / Very Good / Good（质量审核卖家，一年保修）。

**卖家门槛（不满足却使用计划成色 → 🟡 MEDIUM）：**
```
- eBay Top Rated Seller 账号
- 好评率 ≥ 98%
- 「物品与描述不符」率 < 4%
- 「未收到货」率 < 1%
- Certified 级另需：制造商采购单或授权函（90 天内）
- 最少 30 天退货窗口 + 免运费
```

## 假货与仿品（Counterfeit policy，id=4276）

**严禁（🔴 HIGH，可直接下架/封号）：**
```
假货形态：    counterfeit / fake / replica / 1:1 / AAA 复刻 + 品牌名
dupe 陷阱：   "dupe" / "duplicate" / "inspired by [品牌]" 与品牌名/logo 联用
假认证标志：  伪造或无效的 CE / UKCA / UKNI / UL 标志
无授权正品：  展示品牌 logo/商标但非该品牌生产的任何商品
身份存疑：    "不确定是否正品" / "可能是原单" 类表述（政策要求：不确定就不要上架）
```

**合规例外（不违规）：**
```
- 明确标注 "Replica" 的纸币复刻品（单面印刷、尺寸偏离原规格）
- 集邮类的参考伪品（清晰标注、不冒充真邮资）
- 配件类如实标注 "compatible with [品牌]" / "for [品牌]" 且确为兼容件
```

## 知识产权与 VeRO（id=4349）

权利所有人通过 VeRO 计划投诉商标/版权/专利/外观设计侵权，核实后 eBay 直接下架，重复违规封号。

**listing 文案中的商标侵权形态（🔴 HIGH）：**
```
- 关键词堆砌：商品非某品牌生产也非其专用兼容件，却在标题/描述中使用该品牌名引流
- 变形擦边：使用与品牌名近似的拼写/短语制造联想（如 "Rolexx-style"）
- 盗用素材：复制厂商官网图片/文案（无授权）
- 图中贴标：在商品图/描述图上叠加第三方品牌 logo
```

**正当使用（不违规）：**
```
- 销售该品牌正品（卖家为官方店/授权经销商时证据更强）
- 兼容件如实说明 "compatible with" / "fits" + 品牌名
- 描述中做属实的品牌对比（标题中做品牌对比则有风险）
```

## 审查器判定指引（eBay 专用）

按以下顺序判断品牌词命中是否违规：

1. **先看卖家身份**：seller 与品牌一致、或为官方店（officialStore=true）→ 品牌词属正当使用，降级 Info。
2. **再看成色词**：命中词仅为 used / refurbished / pre-owned 等成色描述 → 不违规。
3. **重点排查假货信号**：标题/描述/OCR 图片文字中出现 dupe / replica / 1:1 / "inspired by" + 品牌名、
   或 "不保证正品" 类表述 → 🔴 HIGH。
4. **兼容件豁免**：第三方配件含 "compatible with / for + 品牌" 且未暗示官方出品 → 不违规。
5. **成色与实物矛盾**：文案自称 New 但图片/参数显示明显使用痕迹（或反之）→ 🟡 MEDIUM 提示人工复核。
