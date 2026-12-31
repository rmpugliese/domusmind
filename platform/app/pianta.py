"""
Dalla griglia del robot a un'immagine guardabile.

**PNG scritto a mano, senza librerie.** La piattaforma ha tre dipendenze —
fastapi, uvicorn, pydantic — e una pianta non vale la quarta: Pillow si porta
dietro un runtime intero per fare, qui, una cosa che sono venti righe di `zlib`
e `struct`. È la stessa ragione per cui depthai sta nell'agente della telecamera
e non qui.

I punti con nome **non si disegnano sul raster**: vanno sovrapposti in SVG dalla
pagina. Non è eleganza — è che la griglia è uno sfondo e i punti sono dati, e
mescolarli vorrebbe dire ridisegnare l'immagine ogni volta che un nome cambia.
È anche la forma che servirà a OCIO.
"""

from __future__ import annotations

import base64
import struct
import zlib
from typing import Any

#: Come il robot codifica le celle, misurato il 16 ottobre e dichiarato dal
#: dispositivo stesso nel campo `codifica`. Qui si traduce in grigi:
#: l'ignoto **non deve avere il colore del libero**, altrimenti la pianta
#: dichiara esplorato ciò che non lo è — difetto già fatto una volta.
GRIGI = {
    255: 160,   # ignoto
    0: 255,     # libero
    70: 90,     # dintorni di un ostacolo
    100: 30,    # occupato
}


def png_grigio(larghezza: int, altezza: int, celle: bytes) -> bytes:
    """Un PNG in scala di grigi, senza filtri: una riga, un byte per pixel."""
    # **Dal basso verso l'alto.** La griglia arriva con la riga 0 per prima, e
    # quella riga è il minimo dell'asse Y del mondo; un'immagine invece comincia
    # dall'alto. Disegnandola nell'ordine di arrivo si ottiene una pianta
    # ribaltata — plausibile a vedersi, sbagliata a usarsi, e visibile solo a
    # chi conosce la stanza. L'ha vista subito la persona che ci lavora dentro.
    grezzo = bytearray()
    for y in range(altezza - 1, -1, -1):
        grezzo.append(0)  # tipo di filtro: nessuno
        riga = celle[y * larghezza:(y + 1) * larghezza]
        grezzo.extend(GRIGI.get(b, 200) for b in riga)

    def pezzo(tipo: bytes, dati: bytes) -> bytes:
        return (struct.pack(">I", len(dati)) + tipo + dati
                + struct.pack(">I", zlib.crc32(tipo + dati) & 0xFFFFFFFF))

    return (
        b"\x89PNG\r\n\x1a\n"
        + pezzo(b"IHDR", struct.pack(">IIBBBBB", larghezza, altezza, 8, 0, 0, 0, 0))
        + pezzo(b"IDAT", zlib.compress(bytes(grezzo), 6))
        + pezzo(b"IEND", b"")
    )


def immagine(mappa: dict[str, Any]) -> bytes:
    celle = base64.b64decode(mappa["griglia"])
    larghezza, altezza = int(mappa["larghezza"]), int(mappa["altezza"])
    attese = larghezza * altezza
    if len(celle) < attese:
        celle = celle + bytes([255]) * (attese - len(celle))
    return png_grigio(larghezza, altezza, celle[:attese])


def in_pixel(mappa: dict[str, Any], x: float, y: float) -> tuple[float, float]:
    """
    Da metri a pixel dell'immagine.

    **Il ribaltamento c'è, e sta insieme a quello dell'immagine.** La prima versione
    ribaltava la riga — `altezza - riga` — perché le griglie di questa famiglia
    hanno l'origine in basso a sinistra mentre le immagini ce l'hanno in alto.
    Provato il 16 ottobre: con il ribaltamento **tutti e quattro** i punti con
    nome cadevano nel grigio, cioè fuori dall'area che il robot ha esplorato;
    senza, tutti e quattro cadono su celle esplorate.

    Per un giro è stato tolto, perché senza di esso i punti cadevano nel
    grigio: ma la causa vera era che anche `immagine()` disegnava al contrario,
    e i due errori si annullavano. Chi conosce la stanza ha visto subito che la
    pianta era rovesciata. Adesso **entrambi** raddrizzano, e il risultato è una
    pianta con il nord in alto e i punti al loro posto.
    """
    risoluzione = float(mappa["risoluzione"])
    colonna = (x - float(mappa["origine_x"])) / risoluzione
    riga = (y - float(mappa["origine_y"])) / risoluzione
    return colonna, float(mappa["altezza"]) - riga
