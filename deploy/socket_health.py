"""Container probe; no API credential and no direct TCP listener."""

import http.client
import socket
import sys

connection = http.client.HTTPConnection("localhost", timeout=3)
connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
connection.sock.settimeout(3)
connection.sock.connect("/run/resolve/gunicorn.sock")
connection.request("GET", sys.argv[1] if len(sys.argv) > 1 else "/health/ready/")
response = connection.getresponse()
response.read()
connection.close()
sys.exit(0 if response.status == 200 else 1)
