"""Shared paths for Phase 0 spikes. Inputs are read-only; generated artefacts go to out/ (git-ignored)."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ASSETS = Path(os.environ.get('PERCOLLATE_ASSETS', ROOT / 'assessment-files'))
OUT = Path(os.environ.get('PERCOLLATE_SPIKE_OUT', HERE / 'out'))
OUT.mkdir(parents=True, exist_ok=True)

BID_MODEL_XLSX = ASSETS / 'bid_model.xlsx'
AUCTION_XLSX = ASSETS / 'auction_history.xlsx'
BID_MODEL_JSON = OUT / 'bid_model.json'
AUCTION_JSON = OUT / 'auction.json'
