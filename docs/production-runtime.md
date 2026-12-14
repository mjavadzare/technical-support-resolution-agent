# Production container runtime

Phase 8 prepares an operational Docker candidate; it does not establish hosted production operation or model quality. External hosting and paid model requests remain deferred.

The image defaults to Gunicorn, non-root UID 10001, two threaded workers and a private Unix socket. The development Compose file explicitly selects the development settings and server. Static files are collected at image build time with WhiteNoise's compressed manifest storage; no runtime build, debug file finder or frontend toolchain is required.

`support_agent.production_settings` requires PostgreSQL, a 40-character release SHA, explicit hosts, a strong secret, DEBUG=false, simulator=false and eager=false. It never loads the development `.env`. Build settings are for asset collection only. All application services in a release must use the same image and release identifier.

TLS terminates at the bundled Caddy proxy. Only Caddy and Gunicorn share the socket; no backend TCP port is published. Caddy replaces incoming forwarded protocol headers, and Gunicorn recognizes HTTPS only from this socket. Django does not independently trust a forwarded header. Keep the socket volume private when adapting this deployment.

HTTPS redirect, secure cookies, frame denial and a one-hour HSTS policy are enabled. Exactly two Django deployment checks are silenced: `security.W005` and `security.W021`, because no public domain has been selected and we have not committed its subdomains or requested browser preload. All other deployment warnings fail CI. Review domain ownership and HSTS policy before public hosting.

The request boundary caps declared bodies at 2 MiB; the proxy must also cap streaming bodies. The CSV parser retains its stricter existing limits. Request IDs are generated locally. JSON application logs contain status, duration, method and route **patterns**, with no query string, token, customer body, exception message or traceback. Third-party messages become generic events; inspect durable business error codes and correlated requests for diagnosis. Proxy access logging is disabled. This reduces diagnostic detail deliberately; it is not a promise that host-level tools cannot read process environments or private database contents.

Configuration follows the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/), [WhiteNoise Django guide](https://whitenoise.readthedocs.io/en/stable/django.html), [Gunicorn forwarded-header/socket rules](https://gunicorn.org/reference/settings/) and [Caddy reverse-proxy header handling](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy).

## Maintenance and health

`python manage.py run_maintenance` runs every ten seconds with a per-command limit of 20. A PostgreSQL session advisory lock admits one maintenance cycle at a time, including across duplicate containers. Each cycle resumes existing approved retry intents, republishes bounded outboxes, reconciles attempts and expires interrupted investigations. It does not start new investigations or replay an already-running model conversation. Business-service checks still enforce approval, current versions, deadlines and one retry. A failed step is reported by its fixed command name; the loop survives dependency outages.

The cycle sends a task through Redis to the real worker. Worker health records enqueue time, so an old or replayed message cannot reset freshness. `/health/live/` needs no dependencies; `/health/ready/` checks DB and broker; `/health/operations/` additionally requires successful maintenance and a worker round trip on the current release within 120 seconds. All probes are uncached. The public operations response contains only a coarse status. Compose marks stale services unhealthy; Docker does not automatically restart a container merely because it is unhealthy. Operators must act on this signal. This is a basic health gate, not a latency SLO or full alerting service.

## Operator access

Host administrators can run `operator_access create --username NAME --organization SLUG --create-organization --credentials-file /private/FILE.json`. Omit `--create-organization` when the organization must already exist. The output parent must exist and be private. The command creates a new, non-staff operator with no usable password, writes its token exclusively with Linux mode 0600, and never prints it. Existing usernames and output files are rejected; it never silently promotes or reactivates an account. Do not select a public/static directory. Windows operators must also restrict the directory ACL; POSIX mode alone does not establish a Windows ACL.

`operator_access revoke --username NAME` disables the user, removes the token and appends a credential event. Existing evidence and approvals remain attributable. Background authorization reloads active membership from the database, so revocation invalidates unexecuted approved retries. Already-dispatched work can still finish and be verified. For a replacement credential create a fresh named account, validate its scope, then revoke the old one; in-place token rotation and SSO are not implemented.
