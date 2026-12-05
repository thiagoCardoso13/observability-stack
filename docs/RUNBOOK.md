# Runbook: `SLOErrorBudgetBurn`

The alert links here from its `runbook_url` annotation. It fires when an SLO of `space-booking-api` burns its
30 day error budget faster than allowed, on **two windows at once** (see `slo/slos.yaml`).

| Severity | Burn rate | Windows | Meaning | What to do |
|---|---|---|---|---|
| `page` | 14.4x | 1 h and 5 m | 2% of the monthly budget gone in an hour | act now |
| `page` | 6x | 6 h and 30 m | 5% gone in six hours | act now |
| `ticket` | 3x | 1 d and 2 h | 10% gone in a day | fix this week |
| `ticket` | 1x | 3 d and 6 h | slow leak, budget gone by month end | schedule a fix |

A page inhibits the ticket of the same SLO, so one incident is one notification.

## First two minutes (any SLO)

1. Open the **SLOs and error budget** dashboard (`http://localhost:3000/d/slo`). Which SLO, and is the burn
   still going on (5 minute line high) or already over (5 minute line back down)?
2. Open **Service overview**. Which route moved? Look at *Responses by status class* and the latency heatmap.
3. Click a dot on the heatmap (an exemplar) or a row in *Failed traces* to open one real request in Tempo.
4. From the slowest or failed span use **Logs for this span** to read what the application said at that moment.
5. Check **JVM and database** for a saturated connection pool or a slow query before touching the application.

## availability

*Share of API requests that do not answer 5xx. Objective 99.5% over 30 days.*

Look at:

- *Failed traces*: which span carries the error? A `SELECT`/`INSERT` span failing means the database; a
  controller span failing with no child means application code.
- *Warnings and errors* logs: `Connection is not available`, `HikariPool ... timeout` point at the pool or the
  database; a stack trace with an application class points at a bug (usually a recent deploy).
- *Threads waiting for a connection* above zero for minutes: the pool is starved because queries are slow or
  the database is unreachable.

Common causes and first actions:

| Cause | Evidence | Action |
|---|---|---|
| Database unreachable | every request failing, pool `pending` rising, `Connection refused` in logs | restore the database or its network path; the application recovers by itself |
| Bad deploy | errors start at a version change (`service_version` label) | roll back |
| Dependency overloaded | 5xx only on a few routes, rising query latency | reduce load, then fix the query |

Reproduce locally: `./chaos/outage.sh` (stop with `./chaos/heal.sh`).

## latency

*Share of API requests served in under 250 ms. Objective 95% over 30 days.*

Look at:

- *Latency percentiles* and *Slowest routes*: all routes or one?
- *Query latency percentiles* (from traces): if the database is slow, every route that touches it is slow.
- *Time to get a connection*: waiting for the pool also counts towards request time.
- *GC time* and heap: frequent long collections mean memory pressure.

Reproduce locally: `./chaos/latency.sh 400` (stop with `./chaos/heal.sh`).

## After the incident

- Note how much budget was spent (the *Error budget left* panel). Below 0% the objective was missed.
- If the alert was late or noisy, adjust `slo/slos.yaml`, run `python slo/generate.py`, add a case to
  `slo/tests/burn-rate.test.yaml` that reproduces it, and run `scripts/test-rules.sh`.
