#!/usr/bin/env bash
#
# Porta in aula quello che è cambiato dal 10 novembre 2026.
#
#     ./tools/porta-in-aula.sh            copia e verifica
#     ./tools/porta-in-aula.sh --prova    solo elenco, non copia niente
#
# **Copia solo i file cambiati, non l'intero progetto.** Un rsync di tutto
# porterebbe con sé anche il database, le immagini e il `.env` dell'aula — cioè
# cancellerebbe i piani scritti là e ci scriverebbe sopra le chiavi di casa.
# Qui l'elenco è esplicito e si legge prima di premere invio.
#
# **Non riavvia niente.** Il riavvio chiede la password di sudo, e questo
# script non ne vuole sapere: alla fine stampa i comandi da dare a mano.
#
# Verifica dopo, non prima: confronta gli hash dei file arrivati con quelli
# locali. Un `scp` che fallisce a metà esce con zero più spesso di quanto si
# creda — su rete d'aula, con il portatile che si addormenta, è successo.

set -u

AULA="${AULA:-corsoai@10.103.22.56}"
RADICE_AULA="${RADICE_AULA:-/home/corsoai/domusmind-2026-10-23}"
QUI="$(cd "$(dirname "$0")/.." && pwd)"

# Niente gemelli `._nome` di macOS dentro la copia.
export COPYFILE_DISABLE=1

# I file cambiati dopo l'allineamento del 10 novembre, per cartella di
# destinazione. Ogni riga: percorso relativo alla radice del progetto.
FILE="
oakd/agente.py
platform/app/vista.py
platform/tests/test_vista.py
ocio/app/archivio.py
ocio/app/main.py
ocio/app/pagine.py
ocio/tests/test_t4.py
ocio/tests/test_t6.py
"

echo "Da portare in aula ($AULA:$RADICE_AULA):"
for f in $FILE; do
    if [ ! -f "$QUI/$f" ]; then
        echo "  MANCA  $f" >&2
        exit 1
    fi
    printf '  %-32s %s\n' "$f" "$(shasum -a 256 "$QUI/$f" | cut -c1-12)"
done

if [ "${1:-}" = "--prova" ]; then
    echo
    echo "(--prova: non ho copiato niente)"
    exit 0
fi

echo
echo "Copio..."
for f in $FILE; do
    if ! scp -q "$QUI/$f" "$AULA:$RADICE_AULA/$f"; then
        echo "  ✗ $f non è arrivato" >&2
        exit 1
    fi
done

echo "Verifico gli hash sul posto..."
guai=0
for f in $FILE; do
    locale="$(shasum -a 256 "$QUI/$f" | cut -d' ' -f1)"
    remoto="$(ssh "$AULA" "sha256sum '$RADICE_AULA/$f' 2>/dev/null | cut -d' ' -f1")"
    if [ "$locale" = "$remoto" ]; then
        printf '  ok      %s\n' "$f"
    else
        printf '  DIVERSO %s\n' "$f" >&2
        guai=$((guai + 1))
    fi
done

if [ "$guai" -gt 0 ]; then
    echo >&2
    echo "$guai file non corrispondono: NON riavviare, guarda cosa è successo." >&2
    exit 1
fi

cat <<'FINE'

Tutto arrivato e verificato. Adesso, a mano (serve la password di sudo):

    ssh -t corsoai@10.103.22.56 'sudo systemctl restart domusmind ocio oakd'

Poi controlla che siano ripartiti davvero — `is-active` dice «active» anche
per il processo vecchio che non si è mai fermato:

    ssh corsoai@10.103.22.56 'for u in domusmind ocio oakd; do echo -n "$u "; systemctl show $u -p MainPID --value; done'

E ricorda: dopo il riavvio dell'agente **il rilevamento della telecamera
riparte spento**. Prima di provare la caduta, «Accendi il rilevamento» sulla
OAK-D dal cruscotto.
FINE
