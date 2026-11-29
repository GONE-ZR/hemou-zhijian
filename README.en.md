# Hemou Zhijian

[简体中文](README.md) | English | [中文使用说明](docs/使用说明.md)

[![CI](https://github.com/GONE-ZR/hemou-zhijian/actions/workflows/ci.yml/badge.svg)](https://github.com/GONE-ZR/hemou-zhijian/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-blue.svg)](https://www.python.org/)
[![Demo](https://img.shields.io/badge/Demo-Online-2ea44f)](https://gone-zr.github.io/hemou-zhijian/)

> A simulation-first pest and disease AI backend for smart agriculture.
> The full **sense → decide → actuate** loop runs without a simulator, a camera, or real sensors.

![Dashboard](docs/screenshots/detection.png)

## Overview

Hemou Zhijian is a single-node backend for greenhouse and field agriculture. It connects
environmental and pest sensing, YOLOv8-based pest/disease detection, treatment decisions and
actuator control into one runnable loop. A built-in simulator drives the whole pipeline, so the
project works without MQTT, a camera or real sensors; real hardware plugs in through the MQTT
topic contract without changing the backend.

## Live demo

**https://gone-zr.github.io/hemou-zhijian/** — no installation required.
The hosted demo uses front-end sample data; MQTT, camera, SQLite and actuator pipelines run locally.

<p align="center">
  <img src="docs/screenshots/demo.gif" alt="Walkthrough: upload detection, profit estimate, weather window" width="88%">
</p>

## What it does

- **Sense** — consumes environmental and pest telemetry over MQTT; optionally runs a YOLOv8 segmentation model on a USB camera to count insects and estimate damaged leaf area
- **Decide** — PDI risk index, net-benefit comparison across four treatment plans, trend forecast, confidence interval, human confirmation before dispatch
- **Actuate** — relay mapping for irrigation, spraying, insect lamps and lighting, with interlocks and safety limits
- **Dashboard** — single-port web UI with SSE updates, history charts, alarms, prescriptions and hot model switching
- **Dataset loop** — automatically saves detection frames and labels for retraining

The simulator is the reference data source. Real hardware plugs in through the **MQTT topic contract**;
the backend does not need to change.

## Architecture

```text
sensors / simulator / scripts
        │ MQTT (environment, pest)
        ▼
  MQTT bridge ──────► YOLOv8 vision (optional USB camera)
        │                     │
        ▼                     ▼
  decision engine (PDI / net benefit / forecast)
        │
   ┌────┼──────────────┐
   ▼    ▼              ▼
SQLite  SSE/HTTP     MQTT commands
        dashboard    relays / actuators
```

## Quick start

Requires Windows 10/11 and Python 3.11 (other platforms work; DPAPI secret encryption degrades gracefully).

```powershell
git clone https://github.com/GONE-ZR/hemou-zhijian.git
cd hemou-zhijian
python -m pip install -r requirements.txt

copy config.example.json config.json
python app.py
```

Open <http://127.0.0.1:5001/>.

On first run the app copies `config.example.json` to `config.json` automatically.
`simulator.enabled = true` by default, so demo data drives the whole pipeline even with no MQTT,
no camera and no model.

## Run modes

| Mode | Requirements | Use case |
| --- | --- | --- |
| Pure simulation (default) | Python only | Evaluation, development, demos |
| Simulation + camera | USB camera + `models/best.pt` | Detection and dataset capture |
| Real hardware | MQTT broker + your sensor bridge | Field or lab deployment |

## Configuration

- `config.example.json` — full template without secrets
- `config.json` — created on first run and ignored by git
- Secrets (MQTT password, LLM keys, webhook URLs) are encrypted with Windows DPAPI;
  re-enter them after moving to another machine
- Models, datasets, logs and SQLite live in `data/` and are never committed
- Full option reference: [docs/使用说明.md](docs/使用说明.md) (Chinese)

## Model

Weights are not stored in git. Either download the demo weight from **Releases** and place it at
`models/best.pt`, or upload your own YOLOv8 segmentation weights from the model page.
Without a model the vision channel is disabled; the simulation pipeline still works.

## Connecting real sensors

The backend only depends on MQTT topics (configurable in `config.json → mqtt.topics`):

| Direction | Topic | Purpose |
| --- | --- | --- |
| up | `testtopic/farm/sensor/env` | Environment telemetry |
| up | `testtopic/farm/vision/pest` | Insect count / damaged area |
| down | `testtopic/farm/cmd/device` | Actuator commands |
| up | `testtopic/farm/device/state` | Device state |
| up | `testtopic/farm/device/ack` | Command acknowledgement |
| up | `testtopic/farm/notify/water_fertilizer` | Irrigation / fertilizer advice |

`gateway/` is an example adapter for the IVS virtual simulator, not a required component.
Real sensors publish to the topics above directly.

## Directory structure

```text
app.py                  entry point: config wiring and app startup
core/                   decision, vision, storage, MQTT, auth and routes
gateway/                example IVS simulator adapter (optional)
web/                    dashboard front end (HTML + CSS + JS)
models/                 model weights (not committed)
scripts/                verification, diagnostics, backup and Windows tasks
tests/                  smoke tests and API snapshots
docs/                   maintenance, data shape, MQTT protocol, packaging
examples/               sensor bridge templates (hardware starting point)
```

> Actuator commands can drive real relays. Validate with no load first, enable authentication,
> and put the dashboard behind HTTPS before exposing it to a network.

## Tests

```powershell
python scripts/verify_all.py
```

Covers sandbox rebuild, import smoke, API snapshot comparison, main-flow smoke and desktop checks.
`ruff` is optional.

## Screenshots

| Profit and net-benefit decision | Weather and operation window |
| --- | --- |
| <img src="docs/screenshots/decision.png" alt="Profit estimate"> | <img src="docs/screenshots/weather.png" alt="Weather and operation window"> |

## Security

- Roles: `viewer` (read only), `operator` (execute), `admin` (keys / models / audit)
- All write requests are recorded in the SQLite `audit_log`; request bodies are not stored
- Alert webhooks support Feishu, WeCom, DingTalk and generic endpoints
- The server listens on `127.0.0.1` by default; enable authentication and HTTPS before exposing it
- Upload limit: `server.max_upload_mb` (32 MB by default)
- Do **not** open public issues for vulnerabilities; follow [SECURITY.md](SECURITY.md)

## License

**GNU AGPL v3.0**, see [LICENSE](LICENSE). AGPL is required because the vision stack depends on
[Ultralytics](https://github.com/ultralytics/ultralytics) (AGPL-3.0). If you serve this project over a
network, AGPL section 13 requires offering the corresponding source to users.

Third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Contributing

- Open an issue for bugs or ideas, with steps to reproduce and your environment
- To connect your own sensors, implement a publisher for the topics above and send a PR
- Improvements to docs, adapters and tests are welcome
- If this project helps you, a star is the simplest encouragement

## Disclaimer

For research, teaching and technical validation only. It is **not** pesticide application advice.
Any real spraying, irrigation or equipment control must be reviewed by a qualified agronomist and
comply with local regulations.
