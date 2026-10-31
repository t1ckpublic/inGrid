# 20261031 — 大模型设置「获取模型列表」后模型下拉打不开

## 需求

> 大模型设置的获取模型列表之后 模型的下拉栏打不开

## 现象

大模型配置弹窗里，点「获取模型列表」后端能正常返回候选（提示 `Model list fetched (N)`），
但**模型输入框的候选下拉点不开**、点输入框也不展开，无法从中选模型。

## 根因

Model 字段此前用**原生 `<datalist id="pf-models">`**（`<input list="pf-models">`）承载候选。
原生 datalist 的弹出面板由浏览器实现：在 `.dialog` 弹窗（`position: fixed` 遮罩内、`overflow` 受限）
中点击**不展开**，且候选列表的显示/定位不受页面控制、跨浏览器行为不一致。

即：不是后端没返回，也不是 JS 报错，而是**原生控件在弹窗场景下不可靠**。

## 修复

改为**自绘 combobox**（与项目既有 `user-dropdown` 同风格），完全由 JS 控制展开/收起与定位：

- 输入框 `#pf-model` + 展开按钮 `#pf-model-toggle` + 候选列表 `#pf-model-menu`；
- 「获取模型列表」成功后**自动展开**候选，直接可点选；
- 支持：点输入框展开、点 chevron 切换、点候选项回填并收起、`Esc` 收起、点弹窗其他位置收起。

## 变更清单

| 文件 | 变更 |
|------|------|
| `UI/js/models.js` | `formHtml()` Model 字段 datalist → 自绘 combobox；`wireForm()` 新增展开/收起/渲染/选择逻辑 |
| `UI/pages/models.html` | 新增 `.model-combo` / `-toggle` / `-menu` / `-item` / `-empty` 样式 |
| `UI/tests/image-review.test.js` | mock `element()` 增加 `get/setAttribute`；新增「拉取后自动展开 → 点选回填 → 收起」断言 |

## 验证

见 `验证记录.md`：前端 `14 passed`、扩展 `8 passed`、Agent `160 passed`。
