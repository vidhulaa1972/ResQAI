"""Application entrypoint for ResQAI."""

from __future__ import annotations

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("RESQAI_HOST", "127.0.0.1")
    port = int(os.environ.get("RESQAI_PORT", "5001"))
    debug = os.environ.get("RESQAI_DEBUG", "1") == "1"
    app.run(host=host, port=port, debug=debug)
