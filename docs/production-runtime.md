# Production container runtime

Phase 8 prepares an operational Docker candidate; it does not establish hosted production operation or model quality. External hosting and paid model requests remain deferred.

The image defaults to Gunicorn, non-root UID 10001, two threaded workers and a private Unix socket. The development Compose file explicitly selects the development settings and server. Static files are collected at image build time with WhiteNoise's compressed manifest storage; no runtime build, debug file finder or frontend toolchain is required.

`support_agent.production_settings` requires PostgreSQL, a 40-character release SHA, explicit hosts, a strong secret, DEBUG=false, simulator=false and eager=false. It never loads the development `.env`. Build settings are for asset collection only. All application services in a release must use the same image and release identifier.

TLS terminates at the bundled Caddy proxy. Only Caddy and Gunicorn share the socket; no backend TCP port is published. Caddy replaces incoming forwarded protocol headers, and Gunicorn recognizes HTTPS only from this socket. Django does not independently trust a forwarded header. Keep the socket volume private when adapting this deployment.

HTTPS redirect, secure cookies, frame denial and a one-hour HSTS policy are enabled. Exactly two Django deployment checks are silenced: `security.W005` and `security.W021`, because no public domain has been selected and we have not committed its subdomains or requested browser preload. All other deployment warnings fail CI. Review domain ownership and HSTS policy before public hosting.

The request boundary caps declared bodies at 2 MiB; the proxy must also cap streaming bodies. The CSV parser retains its stricter existing limits. Request IDs are generated locally. JSON application logs contain status, duration, method and route **patterns**, with no query string, token, customer body, exception message or traceback. Third-party messages become generic events; inspect durable business error codes and correlated requests for diagnosis. Proxy access logging is disabled. This reduces diagnostic detail deliberately; it is not a promise that host-level tools cannot read process environments or private database contents.

Configuration follows the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/), [WhiteNoise Django guide](https://whitenoise.readthedocs.io/en/stable/django.html), [Gunicorn forwarded-header/socket rules](https://gunicorn.org/reference/settings/) and [Caddy reverse-proxy header handling](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy).
