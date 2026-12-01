#!/usr/bin/env bash
# Extract per-page layout text from the tender PDF with page markers (input for the Phase 0 tender read).
# Requires poppler (pdftotext, pdfinfo). Output: out/tender/pNNN.txt and out/tender_layout.txt
set -euo pipefail
cd "$(dirname "$0")"
PDF=${1:-${PERCOLLATE_ASSETS:-../../assessment-files}/tender.pdf}
mkdir -p out/tender
N=$(pdfinfo "$PDF" | awk '/^Pages:/{print $2}')
: > out/tender_layout.txt
for i in $(seq 1 "$N"); do
  f=out/tender/p$(printf %03d "$i").txt
  pdftotext -layout -f "$i" -l "$i" "$PDF" "$f"
  words=$(wc -w < "$f")
  [ "$words" -lt 30 ] && echo "low-text page $i ($words words): possibly scanned" >&2
  { echo "=================== [PDF PAGE $i] ==================="; cat "$f"; } >> out/tender_layout.txt
done
echo "pages=$N -> out/tender_layout.txt"
