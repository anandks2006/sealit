FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System libs for OpenCV/Pillow at runtime.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libglib2.0-0 tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-gmail.txt requirements-deploy.txt requirements-postgres.txt requirements-ocria.txt ./
RUN pip install -r requirements.txt -r requirements-gmail.txt -r requirements-deploy.txt -r requirements-postgres.txt -r requirements-ocria.txt \
    && lit models pull ocria-nano

COPY . .

RUN mkdir -p private_media staticfiles

EXPOSE 8000

# Migrate + collect static, then serve with gunicorn (WhiteNoise serves static).
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --timeout 120"]

# OCR note: the image bakes OCRia-nano (requirements-ocria.txt + model pull, ~110 MB;
# needs network at build time). PaddleOCR (requirements-ocr.txt) is intentionally not baked into
# this image — it's a large download and CPU inference is slow in a web
# container. The app runs fully without it (text/PDF extraction + manual
# review), and /health reports database status either way. For a dedicated
# OCR worker container, extend this image with requirements-ocr.txt and run:
#   python manage.py process_evidence_queue --watch
