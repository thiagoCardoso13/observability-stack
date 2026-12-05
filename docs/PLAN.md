# Observability Stack — Project Plan

Working name: `observability-stack`.

## 1. Problem

A service that "seems fine" is not the same as a service that is fine. When a database slows down or a
dependency fails, the team needs three answers fast: *is it hurting users, where is the time going, and
what did the code say when it happened?* This project builds a complete, reproducible observability
stack around a real application and shows it working under load and under injected faults.

The application is [`space-booking-api`](https://github.com/thiagoCardoso13/space-booking-api) (Java 21,
Spring Boot, PostgreSQL), the first project of this portfolio. It is instrumented **without changing a
line of its code**: the OpenTelemetry Java agent is attached at start-up.

## 2. What a visitor can do

1. `docker compose up` and get metrics, traces and logs for a real API in Grafana, already wired together.
2. Start a load scenario, inject a database fault with one command and watch the SLO burn-rate alert fire.
3. Jump from a latency spike on a dashboard to the slow trace behind it (exemplar), and from the trace
   to its log lines.
4. Read how each SLO is defined, how the alert rules are generated from it and how they are tested.

## 3. Scope

**In:** OpenTelemetry Java agent, OpenTelemetry Collector, Prometheus, Alertmanager, Loki, Tempo,
Grafana (all provisioned as code), SLO definitions with generated multi-window burn-rate rules,
`promtool` unit tests for the rules, k6 load scenarios, Toxiproxy fault injection, an end-to-end
verification script and CI that runs it.

**Out:** Kubernetes, multi-tenant setups, long-term storage, paging integrations (the alert receiver is a
local webhook), changes to the instrumented application.

## 4. Architecture

```
 k6 ──HTTP──> app (Spring Boot + OTel agent) ──JDBC──> toxiproxy ──> PostgreSQL
                     │ OTLP (traces, metrics, logs)
                     v
              OTel Collector ──traces──> Tempo
                     │──metrics (Prometheus exporter, exemplars)──> Prometheus ──rules──> Alertmanager ──> webhook
                     └──logs (OTLP)──> Loki
                                   Grafana reads Prometheus, Tempo and Loki
```

- The application only speaks OTLP to the collector. Swapping a backend is a collector change.
- Health probes are dropped in the collector so they do not pollute traces or SLOs.
- Grafana data sources are linked: exemplar -> trace, trace -> logs, log -> trace.

## 5. SLOs

| SLO | SLI | Objective |
|---|---|---|
| Availability | share of API requests that do not answer 5xx | 99.5% over 30 days |
| Latency | share of API requests served in under 250 ms | 95% over 30 days |

Rules are **generated** from `slo/slos.yaml` by `slo/generate.py` (recording rules for the SLI over
several windows, error-budget remaining, multi-window multi-burn-rate alerts: 14.4x/1 h page, 6x/6 h
page, 3x/1 d ticket, 1x/3 d ticket, each also checked on a short window). `promtool test rules`
proves each alert fires for a fault and stays silent for normal noise.

## 6. Phases

| # | Phase | Done when |
|---|---|---|
| 0 | Skeleton | repo, plan, CI validating configs |
| 1 | Telemetry flows | app with agent, collector, Prometheus, Tempo, Loki, Grafana; data of all three kinds visible |
| 2 | Dashboards | service overview (RED), JVM and database, SLO and error budget; provisioned as code |
| 3 | SLOs and alerts | spec, generator, generated rules, Alertmanager, promtool tests, CI check that generated files are current |
| 4 | Load and faults | k6 scenarios, Toxiproxy latency and outage scripts |
| 5 | End to end check | one script proves telemetry, correlation and that a fault fires the alert; runs in CI |
| 6 | Showcase | README with diagram, GIF, runbook for the alert, portfolio card, LinkedIn entry, post text |

## 7. Risks

- Free hosting cannot run this stack. Mitigation: a one-command local demo, a GIF, and a verification
  script that anyone can run; say so in the README.
- Burn-rate alerts need long windows to be meaningful. Mitigation: windows are the real ones; the
  end-to-end test only needs the fast burn (5 min / 1 h) to fire.
- Image and agent versions drift. Mitigation: everything is pinned (agent by checksum), Dependabot for
  the workflow actions.
