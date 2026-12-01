#!/usr/bin/env bash
# Re-run every Phase 0 spike end to end. Requires only Python >= 3.10 (stdlib). Outputs go to ./out (git-ignored).
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
ASSETS=${PERCOLLATE_ASSETS:-../../assessment-files}
mkdir -p out
$PY -I xlsx_inspect.py "$ASSETS/bid_model.xlsx" out/bid_model.json
$PY -I xlsx_inspect.py "$ASSETS/auction_history.xlsx" out/auction.json
echo "== recalc_check";     $PY -I recalc_check.py
echo "== experiments";      $PY -I experiments.py
echo "== auction_profile";  $PY -I auction_profile.py
echo "== replay_frontier";  $PY -I replay_frontier.py
echo "== verify_baseline";  $PY -I verify_baseline.py
