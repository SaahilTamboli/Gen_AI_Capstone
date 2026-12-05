FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY msme_saathi ./msme_saathi
COPY data ./data
ARG PIP_DEFAULT_TIMEOUT=60
RUN pip install --no-cache-dir . \
    && useradd --system saathi \
    && install -d -o saathi /app/data /app/data/qdrant /app/runtime_data /app/portal_data \
    && chown -R saathi:saathi /app/data /app/runtime_data /app/portal_data
USER saathi
EXPOSE 8000
CMD ["uvicorn", "msme_saathi.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
