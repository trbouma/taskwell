FROM nginx:stable-alpine
COPY hosted/nginx.conf /etc/nginx/nginx.conf
COPY hosted/index.html hosted/model-disclaimer.html hosted/preview.css hosted/flower-shop.jpg assets/taskwell-logo.svg website/assets/allowance.js /srv/taskwell/
USER nginx
EXPOSE 8000
ENTRYPOINT ["nginx", "-g", "daemon off;"]
