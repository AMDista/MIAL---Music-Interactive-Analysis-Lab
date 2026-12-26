FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MIAL_HOST=0.0.0.0 \
    MIAL_PORT=8080 \
    MIAL_INSTANCE_DIR=/data

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./
COPY mial ./mial
COPY templates ./templates
COPY static ./static
COPY config ./config

VOLUME ["/data"]
EXPOSE 8080

CMD ["python", "app.py"]
