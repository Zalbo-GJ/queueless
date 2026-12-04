# Production image: the API serves the built frontend; the same image runs the arq worker.
# Build:  docker build -t queueless .
# Run:    docker run -p 8000:8000 -e QL_DATABASE_URL=... -e QL_REDIS_URL=... -e QL_JWT_SECRET=... queueless

FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    QL_STATIC_DIR=/app/static QL_COOKIE_SECURE=true
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --no-cache-dir . && useradd --system --uid 10001 queueless
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY --from=web /web/dist ./static
# Single-container start used by the free Render deploy (render.yaml).
COPY deploy/render-start.sh ./render-start.sh
USER queueless
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
