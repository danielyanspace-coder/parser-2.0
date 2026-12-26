FROM node:22-bookworm-slim AS frontend
WORKDIR /ui
COPY stack/admin/frontend/package.json stack/admin/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY stack/admin/frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY stack/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --create-home --uid 10001 fixture
COPY . /app/checker
COPY --from=frontend /ui/dist /app/checker/stack/admin/frontend/dist
USER fixture
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python","-m","checker.stack.runtime","worker"]
