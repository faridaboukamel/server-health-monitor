# Server health monitor

[![CI](https://github.com/faridaboukamel/server-health-monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/faridaboukamel/server-health-monitor/actions/workflows/ci.yml)

Watches websites, SSL certificates and the server it runs on. When something stays broken it opens an incident and sends one alert. When it recovers, it closes the incident by itself and records how long it lasted.

It comes with a small demo shop that you can break on purpose:

![The dashboard while the demo shop is stopped and started again](docs/screenshots/outage.gif)

*Frames from a real run: the shop container was stopped, the incidents opened, and they closed once it was started again.*

> A personal demo project. The shop is fictional.

## The problem

Small teams often hear about an outage from a customer. Simple uptime scripts swing the other way: they alert on every blip until people ignore them, and they leave no record of what happened. This project aims for the middle: alert once, only when it is real, and keep the history.

## Try it

You need Docker with Compose. No accounts or API keys.

```bash
git clone https://github.com/faridaboukamel/server-health-monitor.git
cd server-health-monitor
docker compose up -d --build --wait
```

Open the dashboard at <http://localhost:8000>, then cause an outage:

```bash
docker compose stop demo      # an incident opens after about 15 seconds
docker compose start demo     # it closes by itself about 10 seconds later
docker compose logs monitor   # the alerts
```

```
WARNING [DOWN] Demo shop: Could not connect: [Errno -2] Name or service not known (failing since 2026-12-26 15:48:08 UTC)
WARNING [RECOVERED] Demo shop: back to normal after 15s
```

Other things to break:

- **Slow or failing site:** use the buttons at <http://localhost:8081>.
- **Certificate about to expire:** `CERT_DAYS=10 docker compose up -d demo`
- **The whole story as a script:** `python3 scripts/demo_outage.py`

To see a dashboard with a day of history, load the sample data into an empty database. The dashboard labels it as made up.

```bash
docker compose down -v
docker compose run --rm monitor seed
docker compose up -d
```

## Features

- **Checks:** HTTP status and response time, certificate expiry (including untrusted or wrong-name certificates), disk, memory and CPU.
- **Fewer false alarms:** an incident needs several failures in a row to open and several good checks to close. Both numbers can be set per monitor.
- **Incident log:** start, end, duration, cause, alerts sent and your own notes on one timeline.
- **Alerts:** console by default, Slack and email if you set them up. Failed deliveries are retried, then shown on the incident.
- **Survives restarts:** restarting the monitor during an outage does not alert again or lose the incident.
- **Watches itself:** `/healthz` fails if any check stops running, and Docker uses it as the health check.
- **Dashboard:** works on phones and with a keyboard, in light and dark mode. No build step.

## How it works

```mermaid
flowchart LR
    config[config.yml] --> runner
    subgraph monitor container
        runner[runner.py<br>one loop per monitor] --> checks[checks.py]
        checks -->|good or bad| store[store.py<br>one transaction]
        rule[incidents.py<br>open or close?] <--> store
        store --> db[(SQLite)]
        store -->|incident changed| alerts[alerts.py]
        db --> web[web.py<br>dashboard and API]
    end
    checks -->|HTTP, TLS| demo[demo shop]
    checks -->|disk, memory, CPU| server[this server]
    alerts --> console
    alerts -.optional.-> slack[Slack]
    alerts -.optional.-> email[Email]
```

The rule that opens and closes incidents is a small function with no clock, network or database: [`monitor/incidents.py`](monitor/incidents.py).

```mermaid
stateDiagram-v2
    Up --> Failing: a check fails
    Failing --> Up: a good check
    Failing --> Down: 3 failures in a row, open incident and alert
    Down --> Recovering: a good check
    Recovering --> Down: a check fails
    Recovering --> Up: 2 good checks in a row, close incident and alert
```

## Watch your own sites

Edit [`config.yml`](config.yml) and restart with `docker compose restart monitor`:

```yaml
monitors:
  - name: My site
    type: http
    url: https://www.example.com/
    max_response_ms: 1500
    interval_seconds: 60

  - name: My certificate
    type: tls
    host: www.example.com
    min_days: 21
```

Typos and out-of-range values stop the monitor at start-up with a message that names the field. For Slack or email, copy `.env.example` to `.env`, fill it in, and run `docker compose up -d`.

## Security

- Only hosts in the config file are contacted. No page or API can add one, and redirects are not followed.
- The dashboard has no login, so Compose publishes it on `127.0.0.1` only. Put it behind a proxy with sign-in before sharing it.
- Requests with an unknown `Host` header are refused, and notes are accepted only as JSON. Together these stop other websites from reaching the dashboard through your browser.
- Secrets live in `.env`, which git ignores. A failed alert logs the error type but never the webhook URL.
- Both containers run as a non-root user.

## Tests

```bash
python3 -m venv .venv && . .venv/bin/activate   # Python 3.13
pip install -r requirements-dev.txt
pytest
```

HTTP and TLS checks are tested against real local servers. GitHub Actions also starts the full stack in Docker, stops the demo shop, and fails unless an incident opens and closes by itself.

Slack is tested against a local stand-in and email against a fake SMTP class. Neither has been tried with a real account.

## Screenshots

| Incident with a note | On a phone, dark mode | Demo shop controls |
| --- | --- | --- |
| ![Dashboard with an open incident](docs/screenshots/outage.png) | ![Dashboard on a phone](docs/screenshots/phone-dark.png) | ![Buttons that break the demo shop](docs/screenshots/demo-controls.png) |

## Limitations

- It watches one server: the one it runs on. On Docker Desktop that means Docker's virtual machine, not your Mac or Windows PC. The disk check sees the disk behind the container's `/`.
- If that server goes down, so does the monitor. Real use needs an outside check on `/healthz`.
- Related monitors are not grouped, so stopping the demo shop opens two incidents: the site and its certificate.
- An alert that is still being retried when the monitor stops is lost.
- "Passed, 24 h" is the share of checks that passed, not true uptime.

## Next steps

- "Depends on" settings, to group related incidents
- Maintenance windows that pause alerts
- A small agent for watching more than one server

## Licence

[MIT](LICENSE)
