#!/usr/bin/env python3
"""
La campanella del timer, sintetizzata.

**Perché generarla invece di scaricarla.** Un file audio preso in rete arriva
con una licenza che nessuno rilegge, e fra due anni nessuno saprà più da dove
veniva. Questo lo si rifà con un comando, e la sua licenza è questo file.

    python3 tools/genera_campanella.py

Scrive `android/app/src/main/res/raw/campanella.wav`. Solo libreria standard:
non vale aggiungere numpy al progetto per trecentomila seni.

**Una campana non è una nota.** Se si sommano armoniche intere viene fuori un
organo. Quello che fa «campana» sono i parziali **inarmonici** — la terza
minore a 1,2 è la firma del bronzo — e il fatto che gli acuti si spengono molto
prima dei gravi: all'inizio senti il colpo, alla fine resta solo il ronzio.
"""

import math
import struct
import wave
from pathlib import Path

FREQUENZA_CAMPIONE = 44100
NOTA_HZ = 880.0          # la5: passa sopra il rumore di una cucina senza stridere
COLPI = (0.0, 1.15)      # due rintocchi, come una campanella vera
CODA_S = 1.6             # quanto si lascia suonare l'ultimo
PICCO = 0.72             # margine prima del fondo scala, per non saturare

#: Ogni parziale: rapporto con la nota, ampiezza, durata di decadimento.
#:
#: I rapporti sono quelli di una campana da torre, misurati dai campanari ben
#: prima che esistesse l'analisi di Fourier: hum a metà, terza minore a 1,2,
#: quinta a 1,5, nominale all'ottava. **Gli acuti decadono più in fretta** — è
#: quella differenza, non lo spettro, a far sentire il metallo colpito.
PARZIALI = (
    (0.50, 0.30, 2.60),   # hum
    (1.00, 1.00, 2.00),   # prime
    (1.20, 0.55, 1.30),   # terza minore
    (1.50, 0.38, 0.95),   # quinta
    (2.00, 0.70, 0.75),   # nominale
    (2.52, 0.22, 0.42),
    (3.01, 0.17, 0.30),
    (4.17, 0.11, 0.18),
)

#: Il colpo del batacchio: un transitorio brevissimo di rumore.
#:
#: Senza, l'attacco è troppo pulito e suona sintetico. Il rumore è
#: deterministico di proposito — un generatore congruenziale a mano invece di
#: `random` — così il file prodotto è **identico a ogni esecuzione** e due
#: build dello stesso codice non differiscono per l'audio.
BATACCHIO_S = 0.012


def _rumore_ripetibile(n: int):
    seme = 12345
    for _ in range(n):
        seme = (1103515245 * seme + 12345) & 0x7FFFFFFF
        yield seme / 0x3FFFFFFF - 1.0


def campione(t: float) -> float:
    """Il valore dell'onda a `t` secondi dall'inizio, sommati tutti i colpi."""
    valore = 0.0
    for inizio in COLPI:
        da = t - inizio
        if da < 0.0:
            continue
        for rapporto, ampiezza, tau in PARZIALI:
            valore += ampiezza * math.exp(-da / tau) * math.sin(
                2.0 * math.pi * NOTA_HZ * rapporto * da)
    return valore


def genera() -> bytes:
    durata = COLPI[-1] + CODA_S
    totale = int(durata * FREQUENZA_CAMPIONE)

    onda = [campione(i / FREQUENZA_CAMPIONE) for i in range(totale)]

    # Il batacchio, su ogni colpo.
    lunghezza = int(BATACCHIO_S * FREQUENZA_CAMPIONE)
    for inizio in COLPI:
        primo = int(inizio * FREQUENZA_CAMPIONE)
        for k, grezzo in enumerate(_rumore_ripetibile(lunghezza)):
            indice = primo + k
            if indice >= totale:
                break
            # Si spegne in pochi millisecondi: è un colpo, non un fruscio.
            onda[indice] += grezzo * 0.8 * (1.0 - k / lunghezza) ** 3

    # **Si normalizza alla fine, non durante.** Scalare ogni parziale a occhio
    # perché «sembri giusto» è il modo di scoprire la saturazione solo sul
    # robot, dove il difetto si sente e non si misura.
    massimo = max(abs(v) for v in onda) or 1.0
    scala = PICCO / massimo

    # Dissolvenza finale: un troncamento netto fa «tac», e quel tac è l'unica
    # cosa che si sente di un file audio fatto male.
    coda = int(0.05 * FREQUENZA_CAMPIONE)

    dati = bytearray()
    for i, v in enumerate(onda):
        if i >= totale - coda:
            v *= (totale - i) / coda
        dati += struct.pack("<h", int(max(-1.0, min(1.0, v * scala)) * 32767))
    return bytes(dati)


def main() -> None:
    destinazione = (Path(__file__).resolve().parent.parent
                    / "android/app/src/main/res/raw/campanella.wav")
    destinazione.parent.mkdir(parents=True, exist_ok=True)

    dati = genera()
    with wave.open(str(destinazione), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(FREQUENZA_CAMPIONE)
        f.writeframes(dati)

    print(f"{destinazione}")
    print(f"  {len(dati) / 2 / FREQUENZA_CAMPIONE:.2f} s, "
          f"{len(dati) // 1024} KB, mono {FREQUENZA_CAMPIONE} Hz")


if __name__ == "__main__":
    main()
