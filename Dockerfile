FROM node:22-slim AS interface
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/fxhedge ./fxhedge
RUN pip install --no-cache-dir . && useradd --create-home --uid 10001 fxhedge
COPY --from=interface /src/dist /app/static
ENV FXHEDGE_STATIC_DIR=/app/static \
    FXHEDGE_DATABASE_URL=sqlite:////data/fxhedge.db
RUN mkdir /data && chown fxhedge /data
USER fxhedge
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status == 200 else 1)"
CMD ["uvicorn", "fxhedge.api:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000"]
