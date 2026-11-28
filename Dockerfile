FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY deployment/docker/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir -r requirements.lock \
    && groupadd --gid 10001 jobapp \
    && useradd --uid 10001 --gid jobapp --no-create-home jobapp
COPY collector/ /app/collector/
COPY config/ /app/config/
COPY core/ /app/core/
COPY documents/ /app/documents/
COPY prompts/ /app/prompts/
COPY scoring/ /app/scoring/
COPY storage/ /app/storage/
COPY web/ /app/web/
COPY workflow/ /app/workflow/
USER 10001:10001
EXPOSE 8765
CMD ["python", "-m", "web.app", "--host", "0.0.0.0", "--port", "8765"]
