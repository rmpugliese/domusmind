#!/bin/bash
#
# Rigenera la presentazione di DomusMind, schermate comprese.
#
#     PASSWORD_ADMIN='...' tools/presentazione/rigenera.sh
#
# Senza password rigenera solo il documento, riusando le schermate già
# presenti in `immagini/` — utile quando è cambiato il testo e non
# l'interfaccia. Con la password rifà prima le due schermate della
# piattaforma, che deve essere in esecuzione su 127.0.0.1:8000.
set -e

QUI="$(cd "$(dirname "$0")" && pwd)"
RADICE="$QUI/../.."
USCITA="$RADICE/DomusMind-presentazione.docx"

if [ -n "$PASSWORD_ADMIN" ]; then
  echo "→ schermate della piattaforma"
  node "$QUI/cattura.js"
else
  echo "→ schermate: riuso quelle in immagini/ (nessuna PASSWORD_ADMIN)"
fi

echo "→ documento"
cd "$RADICE" && node "$QUI/costruisci_presentazione.js" "$USCITA"

echo "→ PDF"
# LibreOffice, dovunque sia: sul PATH o dentro l'app di macOS. Il PDF è la
# copia che si manda a qualcuno — il .docx è quello che si modifica.
SOFFICE="$(command -v soffice || true)"
[ -z "$SOFFICE" ] && [ -x /Applications/LibreOffice.app/Contents/MacOS/soffice ] \
  && SOFFICE=/Applications/LibreOffice.app/Contents/MacOS/soffice

if [ -n "$SOFFICE" ]; then
  "$SOFFICE" --headless --convert-to pdf --outdir "$RADICE" "$USCITA" >/dev/null 2>&1 \
    && echo "  $RADICE/$(basename "${USCITA%.docx}").pdf" \
    || echo "  (conversione fallita)"
else
  echo "  (PDF non generato: LibreOffice non trovato)"
fi

echo "fatto: $USCITA"
