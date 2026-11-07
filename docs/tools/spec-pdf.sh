#!/bin/sh
# Render a Markdown spec to PDF next to it: pandoc → HTML (+ print CSS) → headless Chrome.
# Usage: docs/tools/spec-pdf.sh docs/specs/00-v1-spec.md
set -eu

src="${1:?usage: spec-pdf.sh <file.md>}"
here="$(cd "$(dirname "$0")" && pwd)"
chrome="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
out="${src%.md}.pdf"
title="$(sed -n 's/^# //p' "$src" | head -1)"

command -v pandoc >/dev/null || { echo "pandoc not found (brew install pandoc)" >&2; exit 1; }
[ -x "$chrome" ] || { echo "Chrome not found; set CHROME=/path/to/chrome" >&2; exit 1; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# The page footer shows the document title (Chrome can't read it from the page itself).
sed "s|__TITLE__|$title|" "$here/spec-pdf.style.html" > "$tmp/style.html"
pandoc "$src" -f gfm -t html5 -s --metadata pagetitle="$title" \
  -H "$tmp/style.html" -o "$tmp/spec.html"
"$chrome" --headless=new --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$out" "file://$tmp/spec.html" 2>/dev/null
echo "wrote $out"
