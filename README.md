# Checkweigher — Industrial Monitoring & Analytics

A real-time industrial checkweigher monitoring and analytics platform for A&D AD-4412-CW and AD-4413-CW weighing indicators.

Checkweigher collects production and weighing data directly from industrial weighing controllers, processes it through a centralized backend, and presents actionable production insights through a web-based dashboard.

Designed for on-premise deployment, the platform runs on a Raspberry Pi or a small Linux machine located on the factory network.

## Overview

The system connects to industrial checkweigher indicators over RS-232C and Modbus TCP to collect individual weighing results, production counters, and machine configuration data.

Collected data is stored in PostgreSQL with optional TimescaleDB support, processed by a FastAPI backend, and visualized through a React dashboard.

### Key capabilities

- **Real-time monitoring** — Monitor machine status and incoming weighing results.
- **Production analytics** — Track total production, accepted products, and rejection categories.
- **Weight distribution analysis** — Analyze weight variation, standard deviation, coefficient of variation, and production trends.
- **EGA monitoring** — Monitor EGA% and weight compliance against configured limits.
- **Machine-level insights** — Filter and compare production data across machines.
- **Shift-based reporting** — Analyze production by date and shift, including overnight shifts.
- **Live updates** — Receive machine status and weighing events through Server-Sent Events (SSE).
- **Data export** — Export dashboard data for reporting and further analysis.
- **Offline resilience** — Buffer weighing records locally when the database is unavailable and replay them when connectivity is restored.

## Architecture

```mermaid
flowchart LR
    A["A&D Checkweigher Indicator"] -->|RS-232C| B["Data Collector"]
    A -->|Modbus TCP| B
    B --> C["PostgreSQL / TimescaleDB"]
    B -.->|Database unavailable| D["Local Spool"]
    D -->|Replay| C
    C --> E["FastAPI Backend"]
    E --> F["React Dashboard"]
    E -->|SSE /api/live| F
```

### Data acquisition

The acquisition layer communicates with A&D weighing indicators using two protocols:

| Protocol | Purpose |
|---|---|
| RS-232C | Individual weighing results, product sequence, judgement, and measured weight |
| Modbus TCP | Machine counters, product configuration, limits, and summary statistics |

The collector supports two acquisition modes:

- **Serial mode:** Captures individual weighing events from the indicator.
- **Modbus mode:** Reads machine counters and summary information, deriving production counts from counter deltas.

The combined `serial+modbus` mode uses both data sources.

### Data processing

The backend handles:

- Parsing and normalizing weighing records.
- Machine identification and data association.
- Duplicate sequence detection.
- Production date and shift assignment.
- Aggregation of production and weight statistics.
- Resilient database writes with local spool recovery.

Aggregations use sufficient statistics to ensure volume-weighted results rather than incorrectly averaging machine-level averages.

## Technology Stack

| Component | Technology |
|---|---|
| Frontend | React 19, TypeScript |
| Build Tool | Vite 8 |
| Styling | Tailwind CSS 4, shadcn/ui |
| UI Components | Radix UI |
| Data Fetching | TanStack Query |
| Charts | Recharts |
| Backend | Python, FastAPI |
| Database | PostgreSQL 17 |
| Time-series | TimescaleDB |
| Device Communication | Serial / Modbus TCP |
| Live Updates | Server-Sent Events |
| Package Management | uv, npm |
| Deployment | Docker, Docker Compose |
| Target Hardware | Raspberry Pi / Linux edge computer |

## Repository Structure

```text
checkweigher/
├── backend/
│   ├── src/
│   │   └── checkweigher/
│   │       ├── api/             # FastAPI application and KPI calculations
│   │       ├── collector/       # Industrial data acquisition
│   │       ├── device/          # Serial protocols and Modbus registers
│   │       ├── db/              # Database models and migrations
│   │       └── simulator/       # Simulated checkweigher
│   └── tests/
│
├── web/
│   └── src/
│       ├── components/          # Reusable UI components
│       ├── pages/               # Dashboard pages
│       └── lib/                 # API types, utilities and chart definitions
│
├── deploy/
│   ├── Dockerfile
│   └── docker-compose.yml
│
├── scripts/
│   ├── dev-db.ps1
│   ├── probe.py
│   └── screenshot.py
│
└── AGENTS.md
```

## Getting Started

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- Node.js and npm
- PostgreSQL 17
- Optional: TimescaleDB extension
- Docker and Docker Compose for containerized deployment

### Install on a Windows site PC

1. Put the project folder in its final place (for example `C:\checkweigher`). It needs internet for the first install and 3 GB free.
2. Set the COM port and the indicator's IP address in `backend\config.site1.yaml`.
3. Double-click `install.cmd` and approve the Windows prompt.

It installs what is missing (Python, Node.js, PostgreSQL), builds the dashboard and adds a **Checkweigher Dashboard** icon
to the desktop. From then on the database, collector and dashboard start in the background when the PC turns on, restart
by themselves if one stops, and keep the PC from going to sleep. No windows need to stay open.

- **After changing the settings file:** Start menu > Checkweigher > Restart Checkweigher.
- **To update:** `git pull`, then `install.cmd` again. Recorded data stays; recording pauses for a few seconds.
- **To remove:** `uninstall.cmd`. Recorded data and settings stay in the folder.
- **Log files:** `backend\var\log`.
- **Without administrator approval** (or with `install.cmd -AtLogin`) it starts when the user logs in instead.
- **Another settings file:** `install.cmd -Config config.site2.yaml`. The choice is remembered (`CW_CONFIG`).

### Local Development

The following instructions use Windows PowerShell.

**1. Initialize the development database**

```powershell
.\scripts\dev-db.ps1 init
```

This starts a local PostgreSQL development database on port `5433`, with TimescaleDB support if the extension package is available.

**2. Install backend dependencies**

```powershell
cd backend
uv sync
```

**3. Run database migrations**

```powershell
uv run --no-sync python -m checkweigher.db.migrate
```

**4. Generate sample production history**

```powershell
uv run --no-sync python -m checkweigher.simulator seed --days 7
```

**5. Start the simulated checkweigher**

```powershell
uv run --no-sync python -m checkweigher.simulator run --ppm 90 --drop-rate 0.01 --product-change-min 20
```

The simulator exposes:

