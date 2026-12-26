FROM python:3.12-slim
WORKDIR /app
COPY stack/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --create-home --uid 10001 fixture
COPY . /app/checker
USER fixture
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python","-m","checker.stack.runtime","worker"]
