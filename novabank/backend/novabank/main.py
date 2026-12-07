"""ASGI entry point:  uvicorn novabank.main:app --reload --port 8000"""

import logging

from .api.app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = create_app()
