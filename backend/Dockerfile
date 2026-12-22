FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --create-home nexus
COPY backend backend
USER nexus
CMD ["uvicorn","backend.app.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]

