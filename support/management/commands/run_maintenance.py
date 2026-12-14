import json
import signal
from threading import Event

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from support.operations import maintenance_cycle


class Command(BaseCommand):
    help = "Run bounded recovery and a worker round-trip probe without creating new model runs."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--interval", type=int, default=10)
        parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 100 or not 1 <= options["interval"] <= 60:
            raise CommandError("Limit must be 1..100 and interval 1..60 seconds.")
        stopped = Event()
        if not options["once"]:
            signal.signal(signal.SIGTERM, lambda *_: stopped.set())
            signal.signal(signal.SIGINT, lambda *_: stopped.set())
        while not stopped.is_set():
            close_old_connections()
            try:
                result = maintenance_cycle(options["limit"])
            except Exception:
                result = {"status": "degraded", "failed_steps": ["maintenance_cycle"]}
            self.stdout.write(json.dumps(result))
            self.stdout.flush()
            close_old_connections()
            if options["once"]:
                if result["status"] == "degraded":
                    raise CommandError("Maintenance incomplete; inspect durable state and health.")
                return
            stopped.wait(options["interval"])
