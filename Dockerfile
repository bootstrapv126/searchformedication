FROM python:3.12-slim
# Tesseract + tiếng Việt để OCR các tờ HDSD dạng ảnh scan
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-vie \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytesseract pillow
COPY app ./app
ENV DATA_DIR=/data
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "app.cli", "serve", "--port", "8000"]
