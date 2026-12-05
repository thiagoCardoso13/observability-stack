"""A tiny webhook that prints Alertmanager notifications. Stands in for a pager in the demo."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        payload = json.loads(body or b"{}")
        for alert in payload.get("alerts", []):
            labels = alert.get("labels", {})
            print(
                f"[{alert.get('status', '?').upper()}] {labels.get('alertname')} "
                f"severity={labels.get('severity')} slo={labels.get('slo')} "
                f"- {alert.get('annotations', {}).get('summary', '')}",
                flush=True,
            )
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


HTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
