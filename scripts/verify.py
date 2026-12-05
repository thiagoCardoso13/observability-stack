#!/usr/bin/env python3
"""End-to-end proof that the stack works, using only the Python standard library.

    python scripts/verify.py              # telemetry flows and is correlated (about 1 minute)
    python scripts/verify.py --fault      # also cuts the database and waits for the page to fire (about 10 minutes)

Run it while the stack is up: `docker compose up -d --build --wait`. It sends its own traffic.
Exit code 0 means every check passed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

APP = "http://127.0.0.1:8081"
PROM = "http://127.0.0.1:9090"
ALERTMANAGER = "http://127.0.0.1:9093"
LOKI = "http://127.0.0.1:3100"
TEMPO = "http://127.0.0.1:3200"
GRAFANA = "http://127.0.0.1:3000"
ROOT = Path(__file__).resolve().parent.parent

failures: list[str] = []


def get(url: str, params: dict | None = None, headers: dict | None = None, timeout: float = 15):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
        return json.loads(body) if body else None


def call(method: str, path: str, body: dict | None = None, token: str | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(APP + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as error:
        return error.code, None
    except (urllib.error.URLError, TimeoutError):
        return 0, None


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)
    return ok


def wait_for(description: str, probe, timeout: float, every: float = 5):
    """Calls probe() until it returns something truthy; returns that value or None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = probe()
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(every)
    print(f"  ... gave up waiting for: {description}")
    return None


def prom_value(query: str) -> float | None:
    data = get(f"{PROM}/api/v1/query", {"query": query})["data"]["result"]
    return float(data[0]["value"][1]) if data else None


def traffic(seconds: int) -> None:
    """Browses, books and cancels for a while so that every kind of telemetry has something to show."""
    end = time.time() + seconds
    status, user = call(
        "POST",
        "/api/v1/auth/register",
        {"name": "Verify", "email": f"verify-{int(time.time())}@example.com", "password": "S3cure-pass!"},
    )
    token = None
    if status == 201:
        _, login = call("POST", "/api/v1/auth/login", {"email": user["email"], "password": "S3cure-pass!"})
        token = login["accessToken"] if login else None
    while time.time() < end:
        call("GET", "/api/v1/locations")
        _, spaces = call("GET", "/api/v1/spaces?size=20")
        if spaces and token:
            space = spaces["content"][0]["id"]
            day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 3 * 86400))
            _, slots = call("GET", f"/api/v1/spaces/{space}/availability?date={day}")
            free = [s for s in (slots or []) if s["available"]]
            if free:
                status, booking = call(
                    "POST", "/api/v1/bookings", {"spaceId": space, "startsAt": free[-1]["startsAt"]}, token
                )
                if status == 201:
                    call("DELETE", f"/api/v1/bookings/{booking['id']}", token=token)
        time.sleep(0.15)


def verify_telemetry() -> None:
    print("Telemetry")
    check(
        "application is healthy",
        wait_for("app health", lambda: call("GET", "/actuator/health/liveness")[0] == 200, 120) is True,
    )

    traffic(25)

    targets = get(f"{PROM}/api/v1/targets")["data"]["activeTargets"]
    down = [t["labels"]["job"] for t in targets if t["health"] != "up"]
    check("every Prometheus target is up", not down, f"down: {down}")

    rate = wait_for(
        "request metric",
        lambda: prom_value('sum(rate(http_server_request_duration_seconds_count{job="space-booking-api"}[1m]))'),
        60,
    )
    check("request metrics reach Prometheus", rate is not None and rate > 0)

    check(
        "db connection pool metrics reach Prometheus",
        prom_value('sum(db_client_connections_usage{job="space-booking-api"})') is not None,
    )

    rules = get(f"{PROM}/api/v1/rules")["data"]["groups"]
    broken = [r["name"] for g in rules for r in g["rules"] if r.get("health") == "err"]
    check("every recording and alerting rule evaluates", bool(rules) and not broken, f"broken: {broken}")

    budget = wait_for("budget rule", lambda: prom_value('slo:error_budget_remaining:ratio{slo="availability"}'), 90)
    check("error budget is computed", budget is not None, "recording rules produced nothing")

    now = int(time.time())
    trace_id = wait_for("a trace with database spans", lambda: find_trace_with_db_spans(now - 300, now + 60), 90)
    check("traces with database spans reach Tempo", trace_id is not None)

    lines = wait_for("log lines", lambda: log_trace_ids(now - 300, now + 60), 60)
    check("logs reach Loki carrying a trace id", bool(lines))

    exemplars = get(
        f"{PROM}/api/v1/query_exemplars",
        {
            "query": 'http_server_request_duration_seconds_bucket{job="space-booking-api", http_route=~"/api/.*"}',
            "start": now - 600,
            "end": now + 60,
        },
    )["data"]
    exemplar_ids = {e["labels"].get("trace_id") for series in exemplars for e in series["exemplars"]}
    check("histogram exemplars link metrics to traces", bool(exemplar_ids - {None}))

    spanmetrics = prom_value('sum(traces_spanmetrics_calls_total{service="space-booking-api"})')
    check("Tempo generates span metrics into Prometheus", spanmetrics is not None and spanmetrics > 0)

    dashboards = get(f"{GRAFANA}/api/search", {"type": "dash-db"}, headers=basic_auth())
    check("Grafana provisioned the dashboards", {d["uid"] for d in dashboards} >= {"slo", "service", "runtime"})
    for uid, name in (("prometheus", "Prometheus"), ("loki", "Loki"), ("tempo", "Tempo")):
        try:
            health = get(f"{GRAFANA}/api/datasources/uid/{uid}/health", headers=basic_auth(), timeout=20)
            check(f"Grafana data source {name} is healthy", health.get("status") == "OK", str(health))
        except urllib.error.HTTPError as error:
            check(f"Grafana data source {name} is healthy", False, str(error))


def basic_auth() -> dict:
    import base64

    return {"Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()}


def find_trace_with_db_spans(start: int, end: int) -> str | None:
    query = '{ resource.service.name = "space-booking-api" && span.http.route = "/api/v1/spaces" }'
    found = get(f"{TEMPO}/api/search", {"q": query, "start": start, "end": end, "limit": 10})
    for trace in found.get("traces", []):
        detail = get(f"{TEMPO}/api/traces/{trace['traceID']}")
        spans = [
            s for batch in detail.get("batches", []) for scope in batch.get("scopeSpans", []) for s in scope["spans"]
        ]
        has_db = any(
            a["key"] == "db.system" or a["key"] == "db.system.name" for s in spans for a in s.get("attributes", [])
        )
        if len(spans) > 1 and has_db:
            return trace["traceID"]
    return None


def log_trace_ids(start: int, end: int) -> list[str]:
    result = get(
        f"{LOKI}/loki/api/v1/query_range",
        {
            "query": '{service_name="space-booking-api"} | trace_id != ""',
            "limit": 20,
            "start": f"{start}000000000",
            "end": f"{end}000000000",
        },
    )["data"]["result"]
    return [s["stream"].get("trace_id", "") for s in result if s["stream"].get("trace_id")]


def verify_fault() -> None:
    print("Fault injection: database outage")
    chaos = ROOT / "chaos"
    subprocess.run([str(chaos / "heal.sh")], check=True, capture_output=True)

    # Steady traffic is needed for the alert's minimum request rate; keep it going in the background.
    load = subprocess.Popen(
        [
            "docker",
            "compose",
            "--profile",
            "load",
            "run",
            "--rm",
            "-T",
            "-e",
            "DURATION=25m",
            "-e",
            "RATE=6",
            "-e",
            "NO_THRESHOLDS=1",
            "k6",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(40)
        check("no page is firing before the fault", not firing_pages())
        subprocess.run([str(chaos / "outage.sh")], check=True, capture_output=True)
        started = time.time()

        alert = wait_for("page alert firing in Prometheus", lambda: next(iter(firing_pages()), None), 15 * 60, every=10)
        check("the fast burn-rate alert fires during the outage", alert is not None)
        if alert:
            minutes = (time.time() - started) / 60
            print(
                f"       fired after {minutes:.1f} min: {alert['labels']['slo']} {alert['labels']['burn_rate']}x "
                f"({alert['labels']['long_window']} and {alert['labels']['short_window']})"
            )
            check("it is the availability SLO", alert["labels"]["slo"] == "availability")

            routed = wait_for(
                "alert in Alertmanager",
                lambda: [
                    a
                    for a in get(f"{ALERTMANAGER}/api/v2/alerts")
                    if a["labels"].get("alertname") == "SLOErrorBudgetBurn" and a["labels"].get("severity") == "page"
                ],
                90,
            )
            check("Alertmanager received it", bool(routed))

            logs = subprocess.run(
                ["docker", "compose", "logs", "alert-receiver"], cwd=ROOT, capture_output=True, text=True
            ).stdout
            delivered = wait_for(
                "webhook delivery",
                lambda: (
                    "[FIRING] SLOErrorBudgetBurn"
                    in subprocess.run(
                        ["docker", "compose", "logs", "alert-receiver"], cwd=ROOT, capture_output=True, text=True
                    ).stdout
                ),
                90,
            )
            check("the webhook receiver was notified", bool(delivered) or "[FIRING]" in logs)

        failed_traces = find_failed_trace()
        check("failed requests are visible as error traces in Tempo", failed_traces is not None)
    finally:
        subprocess.run([str(chaos / "heal.sh")], capture_output=True)
        load.terminate()
        subprocess.run(["docker", "compose", "--profile", "load", "rm", "-sf", "k6"], cwd=ROOT, capture_output=True)

    recovered = wait_for(
        "5xx to stop",
        lambda: (
            (
                prom_value(
                    'sum(rate(http_server_request_duration_seconds_count{job="space-booking-api", http_response_status_code=~"5.."}[1m])) or vector(0)'
                )
                or 0
            )
            == 0
        ),
        180,
    )
    check("the service recovers after the fault is removed", recovered is not None)


def firing_pages() -> list[dict]:
    alerts = get(f"{PROM}/api/v1/alerts")["data"]["alerts"]
    return [
        a
        for a in alerts
        if a["labels"].get("alertname") == "SLOErrorBudgetBurn"
        and a["labels"].get("severity") == "page"
        and a["state"] == "firing"
    ]


def find_failed_trace() -> str | None:
    now = int(time.time())
    found = get(
        f"{TEMPO}/api/search",
        {
            "q": '{ resource.service.name = "space-booking-api" && status = error }',
            "start": now - 1200,
            "end": now + 60,
            "limit": 5,
        },
    )
    traces = found.get("traces", [])
    return traces[0]["traceID"] if traces else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fault", action="store_true", help="also inject a database outage and wait for the alert")
    args = parser.parse_args()

    verify_telemetry()
    if args.fault:
        verify_fault()

    print()
    if failures:
        print(f"{len(failures)} check(s) failed: " + "; ".join(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
