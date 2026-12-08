"""Run with python -m catalog from the repository root."""

import logging
import os

from .app import create_app


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [catalog] %(message)s",
    )
    app = create_app()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5001")), threaded=True)


if __name__ == "__main__":
    main()
