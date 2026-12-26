FROM python:3.12-slim AS wire
ADD --checksum=sha256:0f1ba9f460cd4970a94ecb6b4c6414fe39d2f953a265a44f9f63314d39840e47 https://codeload.github.com/trbouma/stroma/tar.gz/b8e09c89acca6c80d3182380b34d823383b5467c /tmp/stroma.tar.gz
RUN mkdir /wire && tar -xzf /tmp/stroma.tar.gz --strip-components=1 -C /wire

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/taskwell
COPY hosted/requirements.txt .
RUN grep -v '^stroma-nostr @ git+' requirements.txt > wheels.txt && pip install --no-cache-dir --only-binary=:all: --require-hashes -r wheels.txt
COPY --from=wire /wire/src/stroma ./stroma
COPY --from=wire /wire/LICENSE ./stroma/LICENSE
COPY --chmod=0644 hosted/identity.py hosted/gateway.py hosted/funding.py hosted/funding.js ./
COPY --chmod=0644 hosted/server.py hosted/index.html hosted/preview.css assets/taskwell-logo.svg website/assets/allowance.js ./
RUN mkdir -p -m 0755 vendor
COPY --chmod=0644 hosted/balances.py hosted/credits.py hosted/vault.py hosted/balances.html hosted/balances.js ./
COPY --chmod=0644 hosted/vendor/clear402/client.py hosted/vendor/clear402/protocol.py ./vendor/clear402/
COPY --chmod=0644 hosted/assignments.py hosted/assignments.js ./
COPY --chmod=0644 taskwell/change_refresh.py ./change_refresh.py
RUN chmod 0755 vendor/clear402
USER 10001:10001
RUN python -c "import assignments, funding"
EXPOSE 8000
CMD ["uvicorn","server:create_app","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers"]
