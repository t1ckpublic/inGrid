# Compliance Scanner UI — 静态前端（nginx 伺服 + /api 反代）
# 构建上下文是仓库根目录（见 docker-compose.yml），以便把 extension/ 打进镜像供下载
FROM nginx:1.27-alpine

RUN apk add --no-cache zip

COPY UI/nginx.conf /etc/nginx/conf.d/default.conf
COPY UI/ /usr/share/nginx/html

# Chrome 扩展打包为 zip，「新建」页的下载按钮指向 /extension.zip
COPY extension/ /tmp/extension
RUN cd /tmp/extension && zip -qr /usr/share/nginx/html/extension.zip . && rm -rf /tmp/extension

EXPOSE 80
