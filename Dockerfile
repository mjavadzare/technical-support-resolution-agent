FROM node:24-alpine AS frontend
WORKDIR /build
COPY package.json package-lock.json tsconfig.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend ./frontend
COPY clinical/source-context-v1.json ./clinical/source-context-v1.json
RUN mkdir -p support/static/support clinical/static/clinical && npm run build

FROM python:3.13-slim
ARG SOURCE_REVISION=unknown
LABEL org.opencontainers.image.revision=$SOURCE_REVISION
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /run/resolve /app/artifacts \
    && chown app:app /app /run/resolve /app/artifacts
COPY --chown=app:app . .
COPY --from=frontend --chown=app:app /build/support/static/support/workspace.js ./support/static/support/workspace.js
COPY --from=frontend --chown=app:app /build/clinical/static/clinical/workspace.js ./clinical/static/clinical/workspace.js
USER app
RUN DJANGO_SETTINGS_MODULE=support_agent.build_settings python manage.py collectstatic --noinput
ENV DJANGO_SETTINGS_MODULE=support_agent.production_settings
CMD ["gunicorn", "--config", "deploy/gunicorn.conf.py", "support_agent.wsgi:application"]
