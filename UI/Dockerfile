# Compliance Scanner UI — 静态前端（nginx 伺服 + /api 反代）
FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY . /usr/share/nginx/html

EXPOSE 80
