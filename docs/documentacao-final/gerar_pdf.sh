#!/usr/bin/env bash
# Gera DOCUMENTACAO_FINAL_SERVIDORES.pdf a partir do Markdown (pandoc + Chrome/Chromium headless).
set -euo pipefail
cd "$(dirname "$0")"
pandoc DOCUMENTACAO_FINAL_SERVIDORES.md -f gfm+raw_html -t html5 -s --no-highlight \
  --metadata pagetitle="Documentação Final — Inicialização e Operação dos Servidores" \
  --css estilo.css --embed-resources -o /tmp/doc-final.html
CHROME=$(command -v google-chrome || command -v chromium || command -v chromium-browser)
"$CHROME" --headless --no-sandbox --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$PWD/DOCUMENTACAO_FINAL_SERVIDORES.pdf" /tmp/doc-final.html
echo "PDF gerado: $PWD/DOCUMENTACAO_FINAL_SERVIDORES.pdf"
