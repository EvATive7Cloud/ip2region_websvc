# IP2Region Web Service

A FastAPI-based IP geolocation query service, supporting both IPv4 and IPv6, based on the [ip2region](https://github.com/lionsoul2014/ip2region) database.

## Features

- IPv4 and IPv6 address lookup
- Bearer Token authentication with multi-token support
- Single and batch query endpoints
- Structured geolocation response
- Loguru logging with file rotation

## Installation

```bash
# Install dependencies
uv sync

# Install dev dependencies (includes pyinstaller)
uv sync --extra dev
```

## Configuration

Copy `.env.example` to `.env` and modify the configuration.

## Database Files

Place the ip2region database files at the following paths:

```
runtime/asset/ip2region_v4.xdb  # IPv4 database
runtime/asset/ip2region_v6.xdb  # IPv6 database
```

## Running

```bash
# Development mode
uv run python app.py

# Or using uvicorn
uv run uvicorn app:app --host 0.0.0.0 --port 36186 --reload
```

## API Documentation

After starting the service, visit `http://127.0.0.1:36186/docs` for Swagger documentation.

## Build

```bash
# Build single exe file
uv run python build.py
```

Output: `dist/ip2region-websvc.exe`

Requirements for running the exe:

- `.env` configuration file
- `runtime/asset/` database files
