"""Run the API: ``python -m api [--host 127.0.0.1] [--port 8000]``.

Uvicorn's proxy-header middleware stays off. The rate limiter (NFR3.2) reads
``X-Forwarded-For`` itself, and only from peers listed in ``rate_limit.trusted_proxies``.
With Uvicorn's default (``--proxy-headers``, trusting 127.0.0.1) the client address is
rewritten from that header before the app sees it, so a loopback client could pick its own
IP and bypass the per-IP quota. Running ``uvicorn`` directly needs ``--no-proxy-headers``.
"""
from __future__ import annotations

import argparse
from typing import Any

import uvicorn


def build_config(app: Any = "api.main:app", *, host: str = "127.0.0.1", port: int = 8000,
                 **overrides: Any) -> uvicorn.Config:
    return uvicorn.Config(app, host=host, port=port, **{**overrides, "proxy_headers": False})


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    uvicorn.Server(build_config(host=args.host, port=args.port)).run()


if __name__ == "__main__":
    main()
