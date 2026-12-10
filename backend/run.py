"""Start the API server.

    python run.py

Why not `uvicorn app.main:app` directly? On Windows, uvicorn picks the
ProactorEventLoop unless it is started with --reload, and psycopg (the
PostgreSQL driver) cannot do async work on that loop. This script always
asks uvicorn for a SelectorEventLoop, so the server behaves the same with
or without auto-reload.
"""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "8000")),
        # Restart automatically when you save a .py file; RELOAD=0 turns it off (tests, CI).
        reload=os.environ.get("RELOAD", "1") != "0",
        loop="asyncio:SelectorEventLoop",
    )
