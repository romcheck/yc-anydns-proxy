# yc-anydns-proxy

`yc-anydns-proxy` is a lightweight, thread-safe DNS proxy designed specifically for multi-VPC infrastructures in Yandex Cloud. 

Instead of querying upstreams sequentially, it initiates a **race condition (parallel queries)** across all configured upstreams simultaneously. The fastest valid response wins, is cached, and is immediately returned to the client.

## Features

* ⚡ Queries all upstreams in parallel; the fastest responder wins.
* 🧠 In-memory caching with configurable maximum size and automated TTL capping to prevent stale data.
* 🛡️ Automatically handles timeouts, malformed packets, and upstream failures gracefully.
* 🪶 Built with Python's native `threading` and `socket` modules, keeping resource consumption at a minimum.

## Architecture

The proxy utilizes a concurrent worker model to minimize resolution latency:

```text
[Client] 
   │ (DNS Request)
   ▼
[yc-anydns-proxy] ──► [Cache Check] ──(Hit)──► [Return Cached Response]
   │ 
   │ (Miss: Initiates Race)
   ├──► Thread 1 ──► Upstream 1 (VPC A) ──┐
   ├──► Thread 2 ──► Upstream 2 (VPC B) ──┼──► (Fastest Valid Response Wins)
   └──► Thread 3 ──► Upstream 3 (VPC C) ──┘
   │
   ▼
[Cache Response & Return to Client]
```

## Configuration

You can easily configure the proxy directly inside the script:

```python
UPSTREAMS = [
    "10.2.0.2",   # VPC A DNS
    "10.5.0.2",   # VPC B DNS
    "10.10.0.2",  # VPC C DNS
    "10.20.0.2",  # VPC D DNS
]

LISTEN = ("127.0.0.1", 2053)
MAX_CACHE_SIZE = 10000  # Maximum number of records in cache
MAX_TTL_LIMIT = 300     # Maximum allowed TTL in seconds
```

## Requirements and Installation

This project uses [uv](https://github.com/astral-sh/uv) for fast Python package and environment management.

* Python >= 3.13
* `dnspython` (automatically managed via `pyproject.toml`)

To set up the environment and install dependencies, simply run:

```sh
uv sync
```

Test the proxy using `dig`:

```sh
dig @127.0.0.1 -p 2053 c-aewu8yaih6pho1jah8ph.rw.mdb.yandexcloud.net
```
