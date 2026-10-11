# 关于新建
1. shopee平台的问题：
   ```
      1. 没有正确获得图片，一张都没有：出现点：<div class="flex flex-column">...</div>
      2. 没有正确获得商家信息，导致一直误判Nike为违规词
   ```
2. ebay平台的问题：
   ```
      1. 同样没有获取图片，一张都没有。出现点：<div class="x-photos-min-view filmstrip filmstrip-x" style="--filmstrip-image-size: 80px;" data-testid="x-photos-min-view">...</div>
      2. 这个平台比较特殊，有二手货，出现关键词不一定违规，所以需要查这个平台相关的政策，添加到agent文件夹的references里
   ```
3. taobao平台问题：
   ```
      1. 图片提取把顾客的评论图也拉取到了，修正
      2. 中文电商平台普遍有图文详情，需要你添加进提取里。出现点：<div class="descVB-container">...</div>
   ```
4. tmall平台问题：
   ```
      1. 图片提取把顾客的评论图也拉取到了，修正
      2. 中文电商平台普遍有图文详情，需要你添加进提取里。出现点：<div data-tabindex="2" class="tabDetailItem--vGqV7O5F" data-before-current-y="983.59375">...</div>
   ```
5. jd平台问题：
   ```
      1. 同样没有获取图片，一张都没有。出现点：<div class="_gallery_1jsf9_1">...</div>
   ```

# 关于项目
1. 

# 关于报告
1. 

# 关于设置
1. 



---

# 其它
1. 

---
# 大体修改方向
1. 修改上述问题
2. 工作留痕，将修改报告存入根目录下的`.traces/`文件夹中，形式例如`.traces/20261002-xxx/修改了什么建立什么文件夹`
   - 例如分为agent提示词修改、程序修改、功能新增等
3. 要格外注意图片的提取！！！