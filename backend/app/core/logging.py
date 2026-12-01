"""Centralised logging: one format, request ids, no secrets or file contents in logs."""
import logging
import sys


def configure_logging(level: str = 'INFO') -> None:
    root = logging.getLogger()
    if any(getattr(h, '_percollate', False) for h in root.handlers):
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    h._percollate = True
    root.addHandler(h)
    root.setLevel(level)
    logging.getLogger('uvicorn.access').setLevel('WARNING')
