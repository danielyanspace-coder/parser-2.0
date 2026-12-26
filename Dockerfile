FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home app && mkdir /data && chown app:app /data
COPY . .
USER app
CMD ["uvicorn","app:factory","--factory","--host","0.0.0.0","--port","8000"]
