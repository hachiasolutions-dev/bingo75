FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    DB_PATH=/data/bingo75.db \
    ENV_PATH=/data/.env \
    CARTONES_INICIALES=500,100 \
    DETRAS_DE_PROXY=1 \
    COOKIE_SEGURA=1 \
    PORT=5000
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data
VOLUME /data
EXPOSE 5000
# UN solo proceso (el canto vive en memoria) con muchos hilos para las conexiones en vivo
CMD ["sh", "-c", "gunicorn app:app --workers 1 --worker-class gthread --threads 200 --timeout 120 --keep-alive 75 --bind 0.0.0.0:${PORT}"]
