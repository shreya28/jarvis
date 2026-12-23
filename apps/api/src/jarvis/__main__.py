"""`python -m jarvis` — run the API on 127.0.0.1:8040.

psycopg's async driver needs a selector event loop on Windows, so the loop is created explicitly
instead of letting uvicorn pick the Proactor loop.
"""

from __future__ import annotations

import asyncio
import os
import sys

import uvicorn


def main() -> None:
    config = uvicorn.Config(
        "jarvis.main:create_app",
        factory=True,
        host=os.environ.get("JARVIS_HOST", "127.0.0.1"),
        port=int(os.environ.get("JARVIS_PORT", "8040")),
        proxy_headers=False,
        server_header=False,
        log_config=None,  # our structlog configuration owns logging
    )
    server = uvicorn.Server(config)
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        runner.run(server.serve())


if __name__ == "__main__":
    main()
