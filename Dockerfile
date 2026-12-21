# --- build the React UI ---
FROM node:24-alpine AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- API + static UI in one small image ---
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    NETOPS_STATIC_DIR=/app/static \
    NETOPS_AUDIT_LOG=/data/audit.jsonl
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=ui /ui/dist ./static
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/status')"
CMD ["uvicorn", "netops.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
