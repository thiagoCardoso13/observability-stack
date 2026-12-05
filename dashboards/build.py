"""Builds the Grafana dashboards (dashboards/*.json) from Python, so panels stay readable in review.

python dashboards/build.py          # writes slo.json, service.json and runtime.json
python dashboards/build.py --check  # exits 1 if the committed JSON is out of date (used by CI)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
TEMPO = {"type": "tempo", "uid": "tempo"}

# One selector for "user traffic": the same one the SLOs use.
TRAFFIC = 'job="space-booking-api", http_route!~"/actuator/.*|/swagger-ui.*|/v3/api-docs.*"'
LAT = "http_server_request_duration_seconds"

GREEN, ORANGE, RED = "#3d9970", "#e69f00", "#d55e00"
BLUE = "#0072b2"


class Board:
    """A tiny helper that lays panels out on Grafana's 24 column grid."""

    def __init__(self, uid: str, title: str, description: str, tags: list[str]):
        self.uid, self.title, self.description, self.tags = uid, title, description, tags
        self.panels: list[dict] = []
        self._id = 0
        self._x = 0
        self._y = 0
        self._row_h = 0

    def _place(self, w: int, h: int) -> dict:
        if self._x + w > 24:
            self.newline()
        pos = {"x": self._x, "y": self._y, "w": w, "h": h}
        self._x += w
        self._row_h = max(self._row_h, h)
        return pos

    def newline(self) -> None:
        self._y += self._row_h
        self._x = 0
        self._row_h = 0

    def add(self, panel: dict, w: int, h: int) -> None:
        self._id += 1
        panel["id"] = self._id
        panel["gridPos"] = self._place(w, h)
        self.panels.append(panel)

    def row(self, title: str) -> None:
        self.newline()
        self._id += 1
        self.panels.append(
            {
                "id": self._id,
                "type": "row",
                "title": title,
                "collapsed": False,
                "gridPos": {"x": 0, "y": self._y, "w": 24, "h": 1},
                "panels": [],
            }
        )
        self._y += 1

    def to_json(self) -> dict:
        return {
            "uid": self.uid,
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
            "schemaVersion": 39,
            "version": 1,
            "editable": False,
            "graphTooltip": 1,
            "timezone": "browser",
            "time": {"from": "now-1h", "to": "now"},
            "refresh": "10s",
            "templating": {"list": []},
            "annotations": {"list": []},
            "links": [
                {"title": "SLOs", "type": "link", "url": "/d/slo", "icon": "dashboard"},
                {"title": "Service", "type": "link", "url": "/d/service", "icon": "dashboard"},
                {"title": "Runtime", "type": "link", "url": "/d/runtime", "icon": "dashboard"},
            ],
            "panels": self.panels,
        }


def target(expr: str, legend: str = "", ref: str = "A", ds: dict = PROM, **extra) -> dict:
    return {"datasource": ds, "expr": expr, "legendFormat": legend, "refId": ref, **extra}


def thresholds(*steps: tuple[str, float | None]) -> dict:
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}


def stat(title: str, expr: str, unit: str, steps: dict, description: str = "", decimals: int | None = None) -> dict:
    defaults: dict = {"unit": unit, "thresholds": steps, "color": {"mode": "thresholds"}}
    if decimals is not None:
        defaults["decimals"] = decimals
    return {
        "type": "stat",
        "title": title,
        "description": description,
        "datasource": PROM,
        "targets": [target(expr)],
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "colorMode": "background",
            "graphMode": "none",
            "reduceOptions": {"calcs": ["lastNotNull"]},
            "textMode": "value",
        },
    }


def timeseries(
    title: str,
    targets: list[dict],
    unit: str = "short",
    description: str = "",
    stack: bool = False,
    lines: list[tuple[float, str, str]] | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    fill: int = 10,
    soft_max: float | None = None,
) -> dict:
    custom = {
        "lineWidth": 2,
        "fillOpacity": fill,
        "showPoints": "never",
        "spanNulls": False,
        "stacking": {"mode": "normal" if stack else "none"},
    }
    if lines:
        custom["thresholdsStyle"] = {"mode": "line"}
    defaults: dict = {"unit": unit, "custom": custom}
    if minimum is not None:
        defaults["min"] = minimum
    if maximum is not None:
        defaults["max"] = maximum
    if soft_max is not None:
        defaults["custom"]["axisSoftMax"] = soft_max
    if lines:
        defaults["thresholds"] = {
            "mode": "absolute",
            "steps": [{"color": "transparent", "value": None}] + [{"color": c, "value": v} for v, c, _ in lines],
        }
    return {
        "type": "timeseries",
        "title": title,
        "description": description,
        "datasource": PROM,
        "targets": targets,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom"},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def table(
    title: str,
    targets: list[dict],
    description: str = "",
    transformations: list[dict] | None = None,
    overrides: list[dict] | None = None,
) -> dict:
    return {
        "type": "table",
        "title": title,
        "description": description,
        "datasource": PROM,
        "targets": targets,
        "transformations": transformations or [],
        "fieldConfig": {"defaults": {}, "overrides": overrides or []},
        "options": {"showHeader": True},
    }


def text(title: str, content: str) -> dict:
    return {"type": "text", "title": title, "options": {"mode": "markdown", "content": content}}


# ------------------------------------------------------------------------------------------------------
def slo_board() -> Board:
    b = Board(
        "slo",
        "SLOs and error budget",
        "Are users being served well enough? Error budget left, how fast it is burning, and what is firing.",
        ["slo", "space-booking-api"],
    )

    b.add(
        text(
            "How to read this",
            "Each SLO has an **error budget**: the share of requests allowed to be bad over 30 days. "
            "**Burn rate 1** spends it exactly in 30 days; **14.4** spends 2% of it in one hour and pages someone. "
            "An alert needs a long window *and* a short window to agree, so a blip does not page and a recovered "
            "incident stops paging quickly. Rules are generated from `slo/slos.yaml`.",
        ),
        24,
        3,
    )

    for slo, label in (("availability", "Availability (non-5xx)"), ("latency", "Latency (under 250 ms)")):
        b.row(label)
        b.add(
            stat(
                "Error budget left (30 d)",
                f'slo:error_budget_remaining:ratio{{slo="{slo}"}}',
                "percentunit",
                thresholds((RED, None), (ORANGE, 0.25), (GREEN, 0.5)),
                "Below 0% the objective is already missed for the window.",
            ),
            4,
            4,
        )
        b.add(
            stat(
                "SLI (30 d)",
                f'1 - slo:sli_error:ratio_rate30d{{slo="{slo}"}}',
                "percentunit",
                thresholds((RED, None), (GREEN, 0.0)),
                "Share of good requests.",
                decimals=3,
            ),
            4,
            4,
        )
        b.add(
            stat(
                "Burn rate (1 h)",
                f'slo:sli_error:ratio_rate1h{{slo="{slo}"}} / on(service, slo) slo:error_budget:ratio{{slo="{slo}"}}',
                "none",
                thresholds((GREEN, None), (ORANGE, 1), (RED, 6)),
                "1 means the budget lasts exactly the window.",
                decimals=1,
            ),
            4,
            4,
        )
        burn = lambda w, slo=slo: (  # noqa: E731
            f'slo:sli_error:ratio_rate{w}{{slo="{slo}"}} / on(service, slo) slo:error_budget:ratio{{slo="{slo}"}}'
        )
        b.add(
            timeseries(
                "Burn rate by window",
                [target(burn("5m"), "5 min", "A"), target(burn("1h"), "1 h", "B"), target(burn("6h"), "6 h", "C")],
                description="Alerts need the long and the short window above the line together.",
                lines=[(14.4, RED, "page"), (6, ORANGE, "page 6h"), (3, BLUE, "ticket")],
                minimum=0,
                soft_max=16,
            ),
            12,
            4,
        )

    b.row("What is firing")
    b.add(
        table(
            "Active alerts",
            [target('ALERTS{alertstate="firing"}', "", "A", format="table", instant=True)],
            "Pending and firing alerts from Prometheus. Notifications arrive in Alertmanager (port 9093).",
            transformations=[
                {
                    "id": "organize",
                    "options": {
                        "excludeByName": {"Time": True, "Value": True, "__name__": True, "alertstate": True},
                        "indexByName": {
                            "alertname": 0,
                            "slo": 1,
                            "severity": 2,
                            "burn_rate": 3,
                            "long_window": 4,
                            "short_window": 5,
                        },
                    },
                }
            ],
        ),
        24,
        5,
    )

    b.row("Traffic behind the SLOs")
    b.add(
        timeseries(
            "Requests per second",
            [target(f"sum(rate({LAT}_count{{{TRAFFIC}}}[1m]))", "requests")],
            unit="reqps",
            minimum=0,
        ),
        8,
        6,
    )
    b.add(
        timeseries(
            "5xx responses per second",
            [target(f'sum(rate({LAT}_count{{{TRAFFIC}, http_response_status_code=~"5.."}}[1m])) or vector(0)', "5xx")],
            unit="reqps",
            minimum=0,
            soft_max=1,
        ),
        8,
        6,
    )
    b.add(
        timeseries(
            "p95 latency",
            [target(f"histogram_quantile(0.95, sum by (le) (rate({LAT}_bucket{{{TRAFFIC}}}[1m])))", "p95")],
            unit="s",
            minimum=0,
            soft_max=0.3,
            lines=[(0.25, RED, "250 ms")],
        ),
        8,
        6,
    )
    return b


def service_board() -> Board:
    b = Board(
        "service",
        "Service overview (RED)",
        "Rate, errors and duration of space-booking-api, with logs and traces one click away.",
        ["red", "space-booking-api"],
    )

    b.row("Rate, errors, duration")
    b.add(
        timeseries(
            "Requests per second by route",
            [target(f"sum by (http_route) (rate({LAT}_count{{{TRAFFIC}}}[1m]))", "{{http_route}}")],
            unit="reqps",
            stack=True,
            minimum=0,
        ),
        8,
        8,
    )
    b.add(
        timeseries(
            "Responses by status class",
            [
                target(
                    f'sum by (class) (label_replace(rate({LAT}_count{{{TRAFFIC}}}[1m]), "class", "${{1}}xx", '
                    f'"http_response_status_code", "(.).."))',
                    "{{class}}",
                )
            ],
            unit="reqps",
            stack=True,
            minimum=0,
            description="4xx is the application refusing a request on purpose (taken slot, bad input). 5xx is a failure.",
        ),
        8,
        8,
    )
    b.add(
        timeseries(
            "Latency percentiles",
            [
                target(
                    f"histogram_quantile({q}, sum by (le) (rate({LAT}_bucket{{{TRAFFIC}}}[1m])))",
                    f"p{int(q * 100)}",
                    ref,
                )
                for q, ref in ((0.5, "A"), (0.95, "B"), (0.99, "C"))
            ],
            unit="s",
            minimum=0,
            lines=[(0.25, RED, "SLO 250 ms")],
        ),
        8,
        8,
    )

    heat = {
        "type": "heatmap",
        "title": "Latency distribution with exemplars",
        "datasource": PROM,
        "description": "Each cell counts requests in a latency bucket. The dots are real requests: click one to open its trace.",
        "targets": [
            target(f"sum by (le) (rate({LAT}_bucket{{{TRAFFIC}}}[1m]))", "{{le}}", format="heatmap", exemplar=True)
        ],
        "fieldConfig": {
            "defaults": {"unit": "s", "custom": {"scaleDistribution": {"type": "linear"}}},
            "overrides": [],
        },
        "options": {
            "calculate": False,
            "yAxis": {"unit": "s"},
            "exemplars": {"color": "#ffffff"},
            "color": {"scheme": "Oranges", "mode": "scheme", "fill": "dark-orange", "steps": 32},
        },
    }
    b.add(heat, 12, 9)
    b.add(
        table(
            "Slowest routes (p95, last 5 min)",
            [
                target(
                    f"histogram_quantile(0.95, sum by (le, http_route, http_request_method) "
                    f"(rate({LAT}_bucket{{{TRAFFIC}}}[5m])))",
                    "",
                    "A",
                    format="table",
                    instant=True,
                )
            ],
            transformations=[
                {
                    "id": "organize",
                    "options": {
                        "excludeByName": {"Time": True},
                        "renameByName": {"Value": "p95 (s)", "http_route": "route", "http_request_method": "method"},
                    },
                },
                {"id": "sortBy", "options": {"sort": [{"field": "p95 (s)", "desc": True}]}},
            ],
            overrides=[
                {
                    "matcher": {"id": "byName", "options": "p95 (s)"},
                    "properties": [{"id": "unit", "value": "s"}, {"id": "decimals", "value": 3}],
                }
            ],
        ),
        12,
        9,
    )

    b.row("Logs and traces for the same service")
    b.add(
        {
            "type": "logs",
            "title": "Warnings and errors",
            "datasource": LOKI,
            "description": "Structured logs shipped through OTLP. A TraceID link appears on lines written during a request.",
            "targets": [
                {
                    "datasource": LOKI,
                    "refId": "A",
                    "queryType": "range",
                    "maxLines": 200,
                    "expr": '{service_name="space-booking-api"} | detected_level=~"warn|error|critical"',
                }
            ],
            "options": {"showTime": True, "wrapLogMessage": True, "enableLogDetails": True, "sortOrder": "Descending"},
        },
        12,
        9,
    )
    b.add(
        {
            "type": "table",
            "title": "Failed traces",
            "datasource": TEMPO,
            "description": "TraceQL: spans that ended in error. Click a trace id to see where the time and the failure were.",
            "targets": [
                {
                    "datasource": TEMPO,
                    "refId": "A",
                    "queryType": "traceql",
                    "limit": 20,
                    "tableType": "traces",
                    "query": '{ resource.service.name = "space-booking-api" && status = error }',
                }
            ],
            "fieldConfig": {"defaults": {}, "overrides": []},
        },
        12,
        9,
    )
    b.add(
        {
            "type": "logs",
            "title": "All application logs",
            "datasource": LOKI,
            "targets": [
                {
                    "datasource": LOKI,
                    "refId": "A",
                    "queryType": "range",
                    "maxLines": 200,
                    "expr": '{service_name="space-booking-api"}',
                }
            ],
            "options": {"showTime": True, "wrapLogMessage": False, "enableLogDetails": True, "sortOrder": "Descending"},
        },
        24,
        8,
    )
    return b


def runtime_board() -> Board:
    b = Board(
        "runtime",
        "JVM and database",
        "What the application is made of: heap, garbage collection, threads, the connection pool and query time.",
        ["jvm", "database", "space-booking-api"],
    )

    b.row("JVM")
    b.add(
        timeseries(
            "Heap used vs limit",
            [
                target('sum(jvm_memory_used_bytes{job="space-booking-api", jvm_memory_type="heap"})', "used", "A"),
                target('sum(jvm_memory_limit_bytes{job="space-booking-api", jvm_memory_type="heap"})', "limit", "B"),
            ],
            unit="bytes",
            minimum=0,
        ),
        8,
        7,
    )
    b.add(
        timeseries(
            "Garbage collection time",
            [
                target(
                    'sum by (jvm_gc_name) (rate(jvm_gc_duration_seconds_sum{job="space-booking-api"}[1m]))',
                    "{{jvm_gc_name}}",
                )
            ],
            unit="percentunit",
            minimum=0,
            description="Share of wall time spent in GC pauses.",
        ),
        8,
        7,
    )
    b.add(
        timeseries(
            "CPU and threads",
            [
                target('jvm_cpu_recent_utilization_ratio{job="space-booking-api"}', "CPU utilisation", "A"),
                target('jvm_thread_count{job="space-booking-api"} / 100', "threads / 100", "B"),
            ],
            unit="percentunit",
            minimum=0,
        ),
        8,
        7,
    )

    b.row("Database connection pool (HikariCP)")
    b.add(
        timeseries(
            "Connections by state",
            [
                target('sum by (state) (db_client_connections_usage{job="space-booking-api"})', "{{state}}", "A"),
                target('max(db_client_connections_max{job="space-booking-api"})', "max", "B"),
            ],
            minimum=0,
            stack=False,
        ),
        8,
        7,
    )
    b.add(
        timeseries(
            "Threads waiting for a connection",
            [target('sum(db_client_connections_pending_requests{job="space-booking-api"})', "pending")],
            minimum=0,
            description="Above zero for long: the pool is the bottleneck (or the database is slow).",
        ),
        8,
        7,
    )
    b.add(
        timeseries(
            "Time to get a connection (avg)",
            [
                target(
                    'sum(rate(db_client_connections_wait_time_milliseconds_sum{job="space-booking-api"}[1m])) '
                    '/ sum(rate(db_client_connections_wait_time_milliseconds_count{job="space-booking-api"}[1m]))',
                    "wait",
                )
            ],
            unit="ms",
            minimum=0,
        ),
        8,
        7,
    )

    b.row("Queries (from traces)")
    q = 'traces_spanmetrics_latency_bucket{service="space-booking-api", span_kind="SPAN_KIND_CLIENT"}'
    b.add(
        timeseries(
            "Query latency percentiles",
            [
                target(f"histogram_quantile({p}, sum by (le) (rate({q}[1m])))", f"p{int(p * 100)}", ref)
                for p, ref in ((0.5, "A"), (0.95, "B"), (0.99, "C"))
            ],
            unit="s",
            minimum=0,
            description="Metrics generated by Tempo from the database spans of the traces.",
        ),
        12,
        7,
    )
    b.add(
        timeseries(
            "Queries per second",
            [
                target(
                    'sum(rate(traces_spanmetrics_calls_total{service="space-booking-api", '
                    'span_kind="SPAN_KIND_CLIENT"}[1m]))',
                    "queries",
                )
            ],
            unit="ops",
            minimum=0,
        ),
        12,
        7,
    )
    return b


BOARDS = {"slo.json": slo_board, "service.json": service_board, "runtime.json": runtime_board}


def render(name: str) -> str:
    return json.dumps(BOARDS[name]().to_json(), indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = [n for n in BOARDS if not (HERE / n).exists() or (HERE / n).read_text() != render(n)]
    if args.check:
        if stale:
            print(f"out of date: {', '.join(stale)}; run `python dashboards/build.py`", file=sys.stderr)
            return 1
        print("dashboards are up to date")
        return 0
    for name in BOARDS:
        (HERE / name).write_text(render(name))
        print(f"wrote dashboards/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
