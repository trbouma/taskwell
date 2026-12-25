FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/taskwell
COPY hosted/requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.txt
COPY hosted/server.py hosted/index.html hosted/preview.css assets/taskwell-logo.svg website/assets/allowance.js ./
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn","server:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers"]
