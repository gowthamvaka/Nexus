FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY backend/requirements.lock backend/
RUN pip install --no-cache-dir --require-hashes -r backend/requirements.lock && useradd --create-home nexus
COPY backend backend
FROM runtime
COPY --from=ui /ui/dist backend/static
USER nexus
CMD ["uvicorn","backend.app.main:app","--host","0.0.0.0","--port","8000","--no-access-log","--timeout-graceful-shutdown","25"]

