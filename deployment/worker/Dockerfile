FROM node:24.9.0-bookworm-slim AS node
FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright HOME=/home/jobapp CODEX_HOME=/home/jobapp/.codex
WORKDIR /app
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm install --global @openai/codex@0.171.0 \
    && npm cache clean --force
COPY deployment/docker/requirements.lock /tmp/app-requirements.lock
COPY deployment/worker/requirements.lock /tmp/worker-requirements.lock
RUN pip install --no-cache-dir -r /tmp/app-requirements.lock -r /tmp/worker-requirements.lock \
    && apt-get update && apt-get install -y --no-install-recommends \
       libreoffice-writer poppler-utils fonts-liberation2 fonts-crosextra-carlito \
       xvfb x11vnc novnc websockify ca-certificates \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 jobapp && useradd --uid 10001 --gid jobapp --create-home jobapp \
    && mkdir -p /browser-data /app/local/generated_documents /app/local/worker_runs \
    && chown -R jobapp:jobapp /home/jobapp /browser-data /app/local
COPY collector/ /app/collector/
COPY config/ /app/config/
COPY core/ /app/core/
COPY documents/ /app/documents/
COPY prompts/ /app/prompts/
COPY scoring/ /app/scoring/
COPY storage/ /app/storage/
COPY web/ /app/web/
COPY workflow/ /app/workflow/
COPY docs/ /app/docs/
COPY README.md /app/README.md
COPY deployment/worker/ /app/deployment/worker/
RUN chmod +x /app/deployment/worker/render_docx.py \
    && ln -s /app/deployment/worker/render_docx.py /usr/local/bin/render_docx
USER 10001:10001
ENTRYPOINT ["python", "-m", "workflow.worker"]
CMD ["check"]
