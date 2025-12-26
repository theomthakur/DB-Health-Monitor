# DB Health Monitor

Database Health Monitor for PostgreSQL and MySQL providing real-time health checks, slow query visibility, replication lag monitoring, index insights, and a safe query killer.

## Architecture

```mermaid
flowchart TD
  UI[Web Dashboard (Flask)] --> API[REST API]
  API --> Engine[Monitoring Engine]
  Engine --> QM[Query Monitor]
  Engine --> CP[Connection Pool]
  Engine --> RL[Replication Lag]
  Engine --> IDX[Index Analyzer]
  Engine --> QK[Safe Query Killer]
  Engine --> MET[Prometheus Metrics]
  Engine --> PG[PostgreSQL Adapter]
  Engine --> MY[MySQL Adapter]
```

## Features

- Health status: slow queries, pool usage, replication lag
- Index insights: basic recommendations and unused index detection
- Safe query killer: thresholds, dry-run, exclusions, confirmation
- Observability: Prometheus metrics, dashboard, REST API, CLI

## Quick Start

### Prerequisites
- Python 3.11 (recommended)
- PostgreSQL or MySQL instance (optional for local demo)

### Setup

```bash
# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Configure
cp config.example.yaml config.yaml
cp .env.example .env
```

### Run

```bash
# Start dashboard & API
python -m dbmonitor.dashboard

# CLI examples
python -m dbmonitor.cli health --database <db-name>
python -m dbmonitor.cli slow-queries --database <db-name> --limit 10
python -m dbmonitor.cli optimize --database <db-name>
python -m dbmonitor.cli kill --database <db-name> --dry-run
```

## Configuration

Edit values in `config.yaml` for your databases and monitoring thresholds. Use environment variables for secrets (see `.env.example`).

## License

MIT License
