# 关于扫描
1. 扒取的图片只有一张，既商品图的第一张，应当把所有的商品图扒取下来
   ```
   https://www.amazon.com/-/zh/dp/B0FGYCJ7NJ/ref=sr_1_1_mod_primary_new?_encoding=UTF8&content-id=amzn1.sym.a64ac9fc-2717-4051-ae96-b2a9a2a6b039&dib=eyJ2IjoiMSJ9.9cAkpMyV23-Ih9Ql0KaiJt3mUl8-q1xR0xUTXa6a9RGh5V5f5IcPgVTgXUi3qsyeRvpi_0NEuu-k0GDH74JAUZd3wBOvRMz6-qqv3UIsqGPmIdzPDlferMFOhOT0v4SYxz0UyYi3R8zB-8VpGvgddHjkRvyArAGevmBOFFB3rD7tsWz_nGTKJDn6WU_-5-gZe90OrobRZRWBHDVMAKZXIs-rk6E-XeTrUAmcwyQzp9M.vR-iMxNd-oX4iOPeySo6-s6zXiWXOZUmb-FFXTxrRpM&dib_tag=se&keywords=electronics%2Btablets&pd_rd_r=a7fa41f4-6e86-4211-b350-7e7bdb3717b3&pd_rd_w=SBdO8&pd_rd_wg=9z4IO&qid=1791364379&sr=8-1&th=1

   以该链接作为母版，进行网页结构分析
   扒取的图片有：
   <ul aria-label="图像缩略图" class="a-unordered-list a-nostyle a-button-list a-declarative a-button-toggle-group a-vertical a-spacing-top-micro regularAltImageViewLayout" ...
   此处的所有图像缩略图
   注：本机网络环境支持连接国际互联网，可以直接打开这个网页
   ```
2. 扫描页的精确扫描在开始后，新建扫描的框就消失了，应当不消失，支持并行扫描
3. 扫描开始后的该项目扫描情况应当新起一页，例如现在有扫描、报告两页，在中间新加一页，叫项目，扫描页改名成新建
4. 项目页仅显示运行状况，每一条的右侧有一个查看报告的按钮
5. 

# 关于报告
1. 报告中的目标/关键词的显示：把目标显示的链接改为商品名，例如"NUBWO HG04L Gaming Headset for PS5/PS4, Xbox Series X|S/Xbox One, Switch"，在失败情况下，既无法获取商品名，再显示连接
2. 报告页的内容横向过长，应当控制在用户当前页面内

# 关于设置
1. 

# 其它
1. 左侧栏的引擎状态去掉
2. 最上面的logo和“合规扫描台”“跨境电商”去掉
3. 左侧栏应当可折叠，折叠后显示图标
4. UI去AI味，具体如何设计UI可以上网查

---

---
# 大体修改方向
1. 修改上述问题
2. 工作留痕，将修改报告存入根目录下的`.traces/`文件夹中，形式例如`.traces/20261002-xxx/修改了什么建立什么文件夹`
   - 例如分为agent提示词修改、程序修改、功能新增等