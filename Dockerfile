FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn
COPY app.py index.html ./
CMD gunicorn --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 8 --timeout 900 app:app
