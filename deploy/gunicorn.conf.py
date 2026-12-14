import os

from support_agent.production_settings import LOGGING

bind = "unix:/run/resolve/gunicorn.sock"
umask = 0o007
workers = 2
worker_class = "gthread"
threads = 2
timeout = 30
graceful_timeout = 30
max_requests = 1000
max_requests_jitter = 100
forwarded_allow_ips = ""
secure_scheme_headers = {"X-FORWARDED-PROTO": "https"}
accesslog = None
logconfig_dict = LOGGING
proc_name = "resolve-" + os.environ["RELEASE_ID"][:12]
