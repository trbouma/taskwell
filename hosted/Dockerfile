FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/taskwell
COPY hosted/requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.txt
COPY --chmod=0644 hosted/identity.py hosted/gateway.py hosted/funding.py hosted/funding.js ./
COPY --chmod=0644 hosted/server.py hosted/index.html hosted/model-disclaimer.html hosted/preview.css hosted/flower-shop.jpg assets/taskwell-logo.svg website/assets/allowance.js ./
RUN mkdir -p -m 0755 vendor
COPY --chmod=0644 hosted/testdrive.py hosted/balances.py hosted/session_work.py hosted/session_images.py hosted/managed_sessions.py hosted/session_link.py hosted/session_link.js hosted/credits.py hosted/vault.py hosted/balances.html hosted/balances.js ./
COPY --chmod=0644 hosted/vendor/clear402/client.py hosted/vendor/clear402/protocol.py ./vendor/clear402/
COPY --chmod=0644 hosted/qwen.py hosted/assignments.py hosted/reports.py hosted/shares.py hosted/share.js hosted/share.html hosted/assignments.js hosted/html-preview.html ./
COPY --chmod=0644 taskwell/change_refresh.py taskwell/metered.py taskwell/service_directory.py taskwell/token_sharing.py ./
COPY --chmod=0644 hosted/pdf-review.mjs ./
COPY --chmod=0644 hosted/vendor/pdfjs/pdf.min.mjs hosted/vendor/pdfjs/pdf.worker.min.mjs hosted/vendor/pdfjs/LICENSE ./vendor/pdfjs/
RUN chmod 0755 vendor/clear402 vendor/pdfjs
USER 10001:10001
RUN python -c "import assignments, funding, reports"
EXPOSE 8000
CMD ["uvicorn","server:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers"]
