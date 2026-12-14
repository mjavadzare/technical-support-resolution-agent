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
USER app
RUN DJANGO_SETTINGS_MODULE=support_agent.build_settings python manage.py collectstatic --noinput
ENV DJANGO_SETTINGS_MODULE=support_agent.production_settings
CMD ["gunicorn", "--config", "deploy/gunicorn.conf.py", "support_agent.wsgi:application"]
