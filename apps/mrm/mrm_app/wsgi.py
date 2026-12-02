"""gunicorn entry point: ``gunicorn mrm_app.wsgi:app``."""

from mrm_app import create_app

app = create_app()
