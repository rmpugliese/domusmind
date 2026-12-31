#!/usr/bin/env python3
"""
Sonda: quanto in basso sta una persona, in centimetri veri.

**Non tocca `agente.py`.** È un programma a sé, che si lancia a mano, misura e
se ne va — come la sonda della presenza sul robot. Quello che funziona resta
dov'è: se questa strada non porta da nessuna parte, si cancella un file.

### La domanda

Riconoscere una persona a terra sembra un problema di visione, e in parte lo è.
Ma il modello di posa (`lite-hrnet`) è *top-down* — vuole l'immagine già
ritagliata — quindi impone una pipeline a due stadi, un secondo modello in
memoria, e un ritaglio dinamico da costruire. Prima di pagare tutto questo vale
la pena chiedersi se basti qualcosa che **la OAK-D sa già fare e che non stiamo
usando: la profondità**.

Con la stereo depth ogni rilevamento porta con sé le sue coordinate nello
spazio, in millimetri. La differenza rispetto a una regola in pixel non è
marginale: *«il riquadro è più largo che alto»* dipende dall'angolo di
montaggio, dalla distanza e dalla prospettiva, e va ritarata per ogni stanza;
*«il centro della persona è a trenta centimetri dal pavimento»* no.

### Il metodo: misurare prima di decidere la soglia

Questa sonda **non decide niente**. Registra, e basta. Si fa una sessione in
piedi e una sdraiati, e poi si guarda se i due insiemi di numeri si separano —
e di quanto. Se si sovrappongono, la strada corta non esiste e si passa alla
posa, sapendo perché.

Scrivere prima la soglia e poi verificarla sarebbe il modo di trovarla giusta
per caso.

### Uso

    # una sessione per volta, davanti alla telecamera
    python3 oakd/prova_profondita.py --etichetta "in piedi"
    python3 oakd/prova_profondita.py --etichetta "a terra"

    # e poi
    python3 oakd/prova_profondita.py --riassunto

⚠️ La OAK-D **la può aprire un processo solo**. Se il rilevamento è acceso
dalla piattaforma, spegnilo (`stop_detection`) prima di lanciare questa sonda,
e riaccendilo dopo.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

MODELLO = "yolov6-nano"
CLASSE_PERSONA = "person"
FPS = 8.0

#: Le due mono sono OV9282 da 1280×800. Metà risoluzione basta per la
#: profondità di un corpo intero e costa la metà.
RISOLUZIONE_MONO = (640, 400)

#: Le misure si accumulano qui, una riga per campione. Un file di testo perché
#: il punto è poterlo guardare, non solo elaborarlo.
MISURE = Path(__file__).resolve().parent / "misure_profondita.jsonl"

#: Ogni quanto scrivere a schermo. Otto fotogrammi al secondo sono illeggibili;
#: una riga al secondo si segue mentre ci si muove davanti alla telecamera.
PAUSA_STAMPA_S = 1.0


def misura(etichetta: str, secondi: float) -> None:
    import depthai as dai

    print(f"Modello {MODELLO}, sessione «{etichetta}», {secondi:.0f} secondi.")
    print("Mettiti nel campo visivo. Ctrl-C per finire prima.\n")

    campioni: list[dict] = []
    try:
        with dai.Pipeline() as pipeline:
            camera = pipeline.create(dai.node.Camera).build()

            # **La coppia stereo va collegata a mano su questa scheda.**
            #
            # `StereoDepth.build(autoCreateCameras=True)` fallisce con «does not
            # have stereo pair available»: su questa DM1098 il campo dell'EEPROM
            # che *dichiara* la coppia è vuoto. Ma le due OV9282 ci sono, su
            # CAM_B e CAM_C, e la calibrazione geometrica è completa —
            # verificato: baseline 7,5 cm, intrinseci ed estrinseci presenti.
            #
            # Mancava l'etichetta, non l'hardware. Fidarsi del rilevamento
            # automatico avrebbe fatto concludere «questa telecamera non sa
            # misurare la profondità», che è falso.
            sinistra = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
            destra = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
            stereo = pipeline.create(dai.node.StereoDepth).build(
                sinistra.requestOutput(RISOLUZIONE_MONO, fps=FPS),
                destra.requestOutput(RISOLUZIONE_MONO, fps=FPS),
            )
            # **La profondità e la rete si contendono gli SHAVE del MyriadX.**
            #
            # Con la stereo nella configurazione ricca, a yolov6-nano ne restano
            # sette e il suo blob ne vuole otto: la pipeline non parte affatto.
            # Il controllo di coerenza sinistra-destra e il subpixel servono a
            # misurare bene i bordi e le distanze lunghe — qui la domanda è «il
            # centro di questa persona è alto trenta centimetri o centoventi»,
            # e a quella si risponde lo stesso.
            # Il controllo sinistra-destra **resta acceso**: senza, la mappa non
            # si può allineare, e allinearla è indispensabile — i riquadri delle
            # persone vivono sul fotogramma a colori (CAM_A), la profondità
            # nasce sulle mono. Senza allineamento si leggerebbe la distanza di
            # un punto vicino a quello giusto, che è il modo silenzioso di
            # sbagliare le misure.
            #
            # Il subpixel e la disparità estesa invece si spengono: servono ai
            # bordi netti e alle distanze lunghe, e costano gli SHAVE che a
            # yolov6-nano mancavano per partire.
            stereo.setLeftRightCheck(True)
            stereo.setSubpixel(False)
            stereo.setExtendedDisparity(False)
            stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)
            rete = pipeline.create(dai.node.SpatialDetectionNetwork).build(
                camera, stereo, dai.NNModelDescription(MODELLO, platform="RVC2"), fps=FPS,
            )
            etichette = rete.getClasses()
            coda = rete.out.createOutputQueue()

            pipeline.start()
            print(f"{'t':>5}  {'X cm':>7} {'Y cm':>7} {'Z cm':>7}  "
                  f"{'largh':>6} {'alt':>6} {'l/a':>5}  conf")
            print("─" * 66)

            inizio = time.time()
            ultima_stampa = 0.0
            while pipeline.isRunning() and time.time() - inizio < secondi:
                pacchetto = coda.tryGet()
                if pacchetto is None:
                    time.sleep(0.02)
                    continue

                for d in pacchetto.detections:
                    if etichette[d.label] != CLASSE_PERSONA:
                        continue
                    p = d.spatialCoordinates
                    # Z a zero vuol dire che la stereo non ha trovato
                    # corrispondenza su quel riquadro: non è una misura, è
                    # l'assenza di una misura, e non va messa nel mucchio.
                    if p.z == 0:
                        continue

                    larghezza = d.xmax - d.xmin
                    altezza = d.ymax - d.ymin
                    campione = {
                        "etichetta": etichetta,
                        "t": round(time.time() - inizio, 2),
                        "x_mm": round(p.x), "y_mm": round(p.y), "z_mm": round(p.z),
                        "largh": round(larghezza, 3), "alt": round(altezza, 3),
                        "rapporto": round(larghezza / altezza, 2) if altezza else 0,
                        "conf": round(d.confidence, 2),
                    }
                    campioni.append(campione)

                    adesso = time.time()
                    if adesso - ultima_stampa >= PAUSA_STAMPA_S:
                        ultima_stampa = adesso
                        print(f"{campione['t']:>5.1f}  {p.x/10:>7.0f} {p.y/10:>7.0f} "
                              f"{p.z/10:>7.0f}  {larghezza:>6.2f} {altezza:>6.2f} "
                              f"{campione['rapporto']:>5.2f}  {d.confidence:.2f}")

            pipeline.stop()
            pipeline.wait()

    except KeyboardInterrupt:
        print("\ninterrotta.")
    except Exception as errore:                                    # noqa: BLE001
        testo = str(errore)
        if "device" in testo.lower() or "busy" in testo.lower():
            sys.exit(
                f"\nNon riesco ad aprire la OAK-D: {testo}\n"
                f"La può usare un processo solo: spegni il rilevamento dalla "
                f"piattaforma (stop_detection) e riprova."
            )
        raise

    if not campioni:
        print("\nNessuna persona misurata: nessun campione da salvare.")
        return

    with MISURE.open("a", encoding="utf-8") as f:
        for c in campioni:
            f.write(json.dumps(c) + "\n")
    print(f"\n{len(campioni)} campioni salvati in {MISURE.name} "
          f"(sessione «{etichetta}»).")


#: Come si chiama la sessione con la persona a terra. Le altre, quali che
#: siano, valgono tutte come «non è caduta».
CADUTA = "a terra"


def percentile(valori: list[float], p: float) -> float:
    ordinati = sorted(valori)
    return ordinati[min(len(ordinati) - 1, int(len(ordinati) * p / 100))]


def riassunto() -> None:
    if not MISURE.exists():
        sys.exit(f"Nessuna misura in {MISURE}. Fai prima almeno una sessione.")

    per_etichetta: dict[str, list[dict]] = {}
    for riga in MISURE.read_text(encoding="utf-8").splitlines():
        if not riga.strip():
            continue
        c = json.loads(riga)
        per_etichetta.setdefault(c["etichetta"], []).append(c)

    # **Percentili, non minimo e massimo.**
    #
    # La prima versione confrontava gli estremi e dichiarava «si sovrappongono
    # di 55 cm» quando nella zona ambigua c'era **un campione su 480**: un
    # singolo scarto di misura bastava a far sembrare inutilizzabile una
    # grandezza che separava benissimo. Era lo strumento a mentire, non il dato.
    print(f"{'sessione':<14} {'n':>5}  {'Y cm  5°':>9} {'25°':>6} {'mediana':>8} "
          f"{'75°':>6} {'95°':>6}   {'l/a mediana':>11}")
    print("─" * 78)
    for nome, campioni in per_etichetta.items():
        y = [c["y_mm"] / 10 for c in campioni]
        r = [c["rapporto"] for c in campioni]
        print(f"{nome:<14} {len(campioni):>5}  {percentile(y, 5):>9.0f} "
              f"{percentile(y, 25):>6.0f} {statistics.median(y):>8.0f} "
              f"{percentile(y, 75):>6.0f} {percentile(y, 95):>6.0f}   "
              f"{statistics.median(r):>11.2f}")

    if CADUTA not in per_etichetta or len(per_etichetta) < 2:
        print(f"\nPer scegliere una soglia servono la sessione «{CADUTA}» e almeno "
              f"un'altra.")
        return

    terra = [c["y_mm"] / 10 for c in per_etichetta[CADUTA]]
    altro = [c["y_mm"] / 10
             for nome, g in per_etichetta.items() if nome != CADUTA
             for c in g]

    # Le due colonne che decidono, e non sono simmetriche: una caduta mancata è
    # un guasto grave, un falso allarme è un fastidio — ma un fastidio che si
    # ripete fa spegnere il sistema, e allora le cadute mancate diventano tutte.
    print(f"\n{'soglia':>8}  {'cadute viste':>13}  {'falsi allarmi':>15}")
    print("─" * 42)
    migliore = None
    for soglia in range(50, 141, 5):
        viste = sum(1 for v in terra if v >= soglia) / len(terra)
        falsi = sum(1 for v in altro if v >= soglia) / len(altro)
        print(f"{soglia:>5} cm  {viste * 100:>12.1f}%  {falsi * 100:>14.2f}%")
        # Fra le soglie che vedono tutto, la più alta: è quella con meno falsi.
        if viste >= 1.0:
            migliore = soglia

    if migliore is not None:
        falsi = sum(1 for v in altro if v >= migliore) / len(altro)
        print(f"\n→ Con la soglia a {migliore} cm si vedono **tutte** le cadute "
              f"misurate, con {falsi * 100:.1f}% di campioni sopra soglia negli "
              f"altri casi.")
        print("  Quei campioni isolati non sono allarmi: un allarme richiede che "
              "la condizione\n  duri (vedi PERSISTENZA), e uno scarto di misura "
              "non dura.")
    else:
        print("\n→ Nessuna soglia vede tutte le cadute: su questo montaggio la "
              "profondità\n  da sola non basta, e servono i punti chiave della "
              "posa.")

    # La taratura per stanza, derivata invece che indovinata: la stessa persona
    # in piedi dice dov'è l'asse della telecamera rispetto al suo corpo, e la
    # soglia si sposta con lei. Serve perché ogni telecamera sarà montata a
    # un'altezza sua, e rifare tutte e tre le sessioni in ogni stanza non è
    # una procedura di installazione accettabile.
    if "in piedi" in per_etichetta and migliore is not None:
        in_piedi = statistics.median(c["y_mm"] / 10 for c in per_etichetta["in piedi"])
        print(f"\nTaratura per le altre stanze: qui una persona in piedi sta a "
              f"Y={in_piedi:.0f} cm,\ne la soglia buona è {migliore} cm — cioè "
              f"**{migliore - in_piedi:.0f} cm più in basso**. In una stanza nuova "
              f"basta\nmisurare una persona in piedi e sommare.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--etichetta", help="come si chiama questa sessione")
    parser.add_argument("--secondi", type=float, default=30.0)
    parser.add_argument("--riassunto", action="store_true")
    scelte = parser.parse_args()

    if scelte.riassunto:
        riassunto()
    elif scelte.etichetta:
        misura(scelte.etichetta, scelte.secondi)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
