FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY msme_saathi ./msme_saathi
COPY data ./data
ARG PIP_DEFAULT_TIMEOUT=60
RUN pip install --no-cache-dir . && useradd --system saathi && install -d -o saathi /app/data/qdrant
USER saathi
EXPOSE 8000
HEALTHCHECK --interval=30s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"]
CMD ["uvicorn", "msme_saathi.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
