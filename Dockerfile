FROM python:3.12-slim
WORKDIR /srv/zhigui
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 zhigui
COPY app/ app/
COPY web/ web/
COPY data/seed/ data/seed/
RUN chown -R zhigui data
USER zhigui
ENV CKB_LLM_PROVIDER=extractive CKB_EMBED_PROVIDER=hash OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8018", "--no-access-log"]
