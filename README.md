# ANRI — Distributed NLP Sentiment Analysis Service

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask%20%2B%20Gunicorn-REST%20API-000000?logo=flask&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-Message%20Queue-DC382D?logo=redis&logoColor=white)
![ONNX Runtime](https://img.shields.io/badge/ONNX%20Runtime-NLP%20Inference-005CED?logo=onnx&logoColor=white)
![MariaDB](https://img.shields.io/badge/MariaDB-Persistent%20History-003545?logo=mariadb&logoColor=white)
![Nginx](https://img.shields.io/badge/Nginx-Reverse%20Proxy-009639?logo=nginx&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker%20Compose-5%20Services-2496ED?logo=docker&logoColor=white)

**ANRI** (*AI-Powered Review Sentiment Analysis*) is an asynchronous, distributed backend service that scores batches of product reviews on a **1-to-5 star scale** using a multilingual quantized NLP model.

The architecture fully decouples HTTP request handling from CPU-intensive NLP inference by combining an **Nginx** reverse proxy, a **Flask + Gunicorn** REST API, a **Redis** message queue and state store, a multithreaded **ONNX Runtime** worker, and **MariaDB** for persistent job history.

---

## System Architecture

![ANRI Distributed System Architecture](docs/architecture.jpeg)

### Services Overview

| Service | Technology | Responsibility |
| :--- | :--- | :--- |
| **Reverse Proxy (`nginx`)** | Nginx | Single public entry point (`:80`). Routes incoming traffic to the API while keeping internal services isolated. |
| **REST API (`api`)** | Flask + Gunicorn (4 workers) | Handles HTTP Basic Auth, request validation, UUID generation, Redis job queueing, progress polling, job history queries, and CSV exports. |
| **Queue & State (`redis`)** | Redis | Message broker (`RPUSH` / `BLPOP`) and real-time job state store (`entrada`, `progreso`, `resultado`). |
| **NLP Worker (`servidor`)** | Python + `threading` + ONNX Runtime | Blocking queue consumer that spawns a worker thread per job and runs a quantized multilingual sentiment model loaded once in shared memory. |
| **Database (`mariadb`)** | MariaDB + `PyMySQL` | Stores persistent records of completed jobs, input reviews, and predicted star ratings. |
| **CLI Client (`cliente/`)** | Python + `Click` | Command-line client to submit review batches, poll live progress (`--esperar`), and query job history. |

---

## Project Structure

```text
anri-service/
├── api/
│   └── api_flask.py          # REST API (Flask, HTTP Basic Auth, Redis, MariaDB, CSV export)
├── worker/
│   ├── servidor_proc.py      # Multithreaded Redis queue consumer & DB persistence
│   └── modelo_nlp.py         # ONNX Runtime inference wrapper & tokenizer loader
├── cliente/
│   └── cli_anri.py           # Click-based CLI client
├── db/
│   └── init.sql              # MariaDB initialization schema
├── nginx/
│   └── default.conf          # Reverse proxy configuration (:80 -> api:5000)
├── docs/
│   └── architecture.png      # Architecture diagram
├── Dockerfile_api            # API container image (Flask + Gunicorn)
├── Dockerfile_servidor       # NLP worker container image (ONNX Runtime)
└── docker-compose.yml        # Full 5-service orchestration
```

---

## Quick Start (Docker Compose)

### Prerequisites
* Docker & Docker Compose v2 (`docker compose`).

### Launch the full stack

```bash
git clone [https://github.com/JorgeCA05/anri-service.git](https://github.com/JorgeCA05/anri-service.git)
cd anri-service
docker compose up -d --build
```

> **Model cache note:** On first startup, if `./models_cache` is empty, the worker automatically downloads the quantized ONNX model (~164 MB) and caches it locally for fast subsequent restarts.

Check that all 5 containers are running:

```bash
docker compose ps
```

Stop and remove containers (preserving the MariaDB volume and local model cache):

```bash
docker compose down
```

---

## REST API

All endpoints are protected with **HTTP Basic Authentication** (default credentials configurable via environment variables: `admin` / `anri2026`).

| Method | Endpoint | Description | Response |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/trabajos` | Submits and queues a new review batch | `202 Accepted` (`job_id` & `url_estado`) |
| `GET` | `/api/v1/trabajos/<job_id>` | Returns progress (`0`–`100`) and final star ratings once completed | `200 OK` / `404 Not Found` |
| `GET` | `/api/v1/trabajos/<job_id>/csv` | Downloads per-review scores for a completed job as CSV | `200 OK` (`text/csv`) |
| `GET` | `/api/v1/historial` | Lists completed jobs stored in MariaDB | `200 OK` (JSON) |
| `GET` | `/api/v1/historial/csv` | Downloads the full job history as CSV | `200 OK` (`text/csv`) |

### Redis Messaging Protocol & Fault Tolerance

1. **Enqueue (`API -> Redis`):** The API generates a `UUIDv4`, stores `trabajo:<job_id>:entrada` (product & review batch JSON) and initializes `trabajo:<job_id>:progreso` to `"0"` before pushing the ID with `RPUSH trabajos <job_id>`.
2. **Process (`Worker <-> Redis`):** The worker blocks on `BLPOP trabajos`, dispatches a thread per job, updates `trabajo:<job_id>:progreso` after each review, and upon reaching `100%` writes `trabajo:<job_id>:resultado` and persists the job to MariaDB.
3. **Resilience:** If the NLP worker goes offline, the API keeps accepting requests and buffering job IDs in Redis; as soon as the worker restarts, all queued jobs are automatically processed.

---

## Usage Examples

### Using the Click CLI (`cliente/cli_anri.py`)

```bash
# Submit reviews and poll progress until completion
python3 cliente/cli_anri.py --url [http://127.0.0.1](http://127.0.0.1) enviar \
  --producto "Mechanical Keyboard" \
  -r "Super comfortable for coding, great tactile feedback" \
  -r "Way too loud and one keycap came loose" \
  --esperar

# Fetch completed job history from MariaDB
python3 cliente/cli_anri.py --url [http://127.0.0.1](http://127.0.0.1) historial
```

### Using HTTPie

```bash
# Submit a new job (supports multilingual reviews, including English and Spanish)
http -a admin:anri2026 POST [http://127.0.0.1/api/v1/trabajos](http://127.0.0.1/api/v1/trabajos) \
  producto="Wireless Headphones" \
  resenas:='["Outstanding noise cancellation and comfort", "Battery life is shorter than advertised"]'

# Poll job status / retrieve results
http -a admin:anri2026 GET [http://127.0.0.1/api/v1/trabajos/](http://127.0.0.1/api/v1/trabajos/)<job_id>

# Retrieve job history
http -a admin:anri2026 GET [http://127.0.0.1/api/v1/historial](http://127.0.0.1/api/v1/historial)
```

---

## Environment Variables

| Variable | Service(s) | Default | Description |
| :--- | :--- | :--- | :--- |
| `REDIS_HOST` | `api`, `servidor` | `localhost` (`redis` in Docker) | Redis hostname |
| `DB_HOST` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `api`, `servidor` | `localhost` / `anri_db` / `anri_user` | MariaDB connection settings |
| `API_USER` / `API_PASSWORD` | `api` | `admin` / `anri2026` | HTTP Basic Auth credentials |
| `MODEL_DIR` | `servidor` | `./models_cache` | Local directory for cached ONNX model files |
| `DELAY_SEGUNDOS` | `servidor` | `2.0` | Optional per-review delay to observe concurrent progress |

---

## License

This project is licensed under the terms of the `LICENSE` file included in this repository.
