# Fault injection

Faults are injected between the application and PostgreSQL with [Toxiproxy](https://github.com/Shopify/toxiproxy),
so no application code or database setting changes. Run any script while `docker compose --profile load up k6`
is producing traffic, and watch the **SLO and error budget** dashboard.

| Script | What it does | What you should see |
|---|---|---|
| `./chaos/latency.sh [ms]` | adds latency (default 400 ms) to every database packet | latency SLO burns, `SLOErrorBudgetBurn` for `latency` fires after a few minutes |
| `./chaos/outage.sh` | cuts the database connection | requests fail with 5xx, the fast `availability` burn pages after about 4 minutes |
| `./chaos/heal.sh` | removes every fault | the burn rate falls, the alert resolves |
| `./chaos/status.sh` | lists active faults | |
