#!/usr/bin/env python3
"""
Prova le telecamere EZVIZ: cosa risponde in casa, e cosa dal cloud.

Serve per il tentativo di aprire RTSP: dopo ogni modifica nell'app si rilancia
questo e in dieci secondi si sa se è servita, invece di dedurlo. La parte di
rete **non ha dipendenze** e funziona subito; la parte cloud si accende da sé
se `pyezviz` è installato.

    python3 tools/prova_ezviz.py                        # solo la rete di casa
    python3 tools/prova_ezviz.py --codice ABCDEF        # prova anche RTSP
    python3 tools/prova_ezviz.py --cloud                # aggiunge stato e foto

Il **codice di verifica** è quello stampato sull'etichetta della telecamera,
sei lettere maiuscole: è la password dello stream, e non ha niente a che fare
con quella dell'account. Si può mettere nel `.env` come `EZVIZ_CODICE` invece
di passarlo ogni volta.

⚠️ Gli indirizzi si cercano **in casa**, non si chiedono al cloud. Misurato il
21 agosto 2026: per una delle due telecamere il servizio dichiarava
`192.168.1.4`, che è un altro dispositivo, e `local_rtsp_port: 554` su una
porta che rifiuta le connessioni. Due campi che affermano senza corrispondere,
nello stesso profilo.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent

#: Le porte che dicono qualcosa. 554 è RTSP — l'unica che ci interessa aprire.
#: 8000 e 9010 sono il protocollo proprietario Hikvision, sempre presenti e
#: inutilizzabili senza il loro SDK.
PORTE = {80: "web", 443: "web sicuro", 554: "RTSP", 8000: "Hikvision",
         8554: "RTSP alternativa", 9010: "Hikvision"}

#: I percorsi che le EZVIZ usano per lo stream, in ordine di probabilità.
#:
#: Il primo è quello vero, verificato con VLC su una ezTube: è la forma
#: Hikvision classica, e nella prima versione di questo elenco **mancava**.
#: Peggio: la telecamera risponde `200 OK` a un DESCRIBE su `/H.264`, che non
#: è lo stream principale — cioè uno dei percorsi sbagliati dava la risposta
#: giusta, ed è il modo più efficace di far concludere che si è finito.
PERCORSI = ("/h264/ch1/main/av_stream", "/h264/ch1/sub/av_stream",
            "/Streaming/Channels/101", "/H.264", "/h264_stream", "/live0")


def env(nome: str) -> str:
    percorso = RADICE / ".env"
    if percorso.exists():
        for riga in percorso.read_text().splitlines():
            riga = riga.strip()
            if riga.startswith(nome + "="):
                return riga.partition("=")[2].strip().strip("'\"")
    return os.environ.get(nome, "")


def telecamere_in_casa() -> list[tuple[str, str]]:
    """
    Chi risponde su **8000 e 9010 insieme**: è l'impronta delle EZVIZ.

    La sola 8000 non basta — ce l'hanno anche il router di casa e il Mac, per
    ragioni loro, e la prima versione di questa funzione me li elencava come
    telecamere. Due porte insieme non capitano per caso.

    Si parte dalla cache ARP: è il modo di trovarle senza chiedere al cloud e
    senza scandire la rete intera.
    """
    trovate = []
    try:
        uscita = subprocess.run(["arp", "-a"], capture_output=True, text=True,
                                timeout=10).stdout
    except Exception:
        uscita = ""
    indirizzi = sorted(set(re.findall(r"\((\d+\.\d+\.\d+\.\d+)\)", uscita)))
    for ip in indirizzi:
        if apre(ip, 8000, 1.5) and apre(ip, 9010, 1.5):
            nome = ""
            for riga in uscita.splitlines():
                if f"({ip})" in riga:
                    nome = riga.split()[0]
            trovate.append((ip, nome))
    return trovate


def apre(ip: str, porta: int, attesa: float = 3.0) -> bool:
    try:
        s = socket.create_connection((ip, porta), timeout=attesa)
        s.close()
        return True
    except Exception:
        return False


def _digest(utente: str, codice: str, metodo: str, uri: str, sfida: str) -> str:
    """
    La risposta all'autenticazione Digest, calcolata a mano.

    Le credenziali nell'URL — `rtsp://utente:codice@…` — **non bastano**: sono
    una convenzione dei lettori video, non del protocollo. Il server manda un
    `401` con un `nonce`, e la risposta va calcolata su quello. Senza, ogni
    percorso risponde `401` e non si distingue «lo stream non c'è» da «non ho
    fatto l'autenticazione»: due diagnosi opposte con lo stesso sintomo.
    """
    campi = dict(re.findall(r'(\w+)="([^"]*)"', sfida))
    realm, nonce = campi.get("realm", ""), campi.get("nonce", "")
    ha1 = hashlib.md5(f"{utente}:{realm}:{codice}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{metodo}:{uri}".encode()).hexdigest()
    risposta = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
    return (f'Digest username="{utente}", realm="{realm}", nonce="{nonce}", '
            f'uri="{uri}", response="{risposta}"')


def _describe(ip: str, uri: str, intestazioni: str = "") -> str:
    s = socket.create_connection((ip, 554), timeout=6)
    s.sendall(f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: 1\r\n"
              f"Accept: application/sdp\r\n{intestazioni}\r\n".encode())

    # Si leggono **gli header, poi esattamente il corpo dichiarato**. La prima
    # versione continuava a chiedere dati finché non riconosceva un SDP, e su
    # una risposta `401` — che un corpo non ce l'ha — restava ferma fino al
    # timeout: cinque percorsi tutti «timed out», e nessun modo di distinguerli
    # da una telecamera che non risponde. Il difetto era nel lettore, non nella
    # telecamera.
    dati = b""
    while b"\r\n\r\n" not in dati:
        pezzo = s.recv(2048)
        if not pezzo:
            break
        dati += pezzo

    intestazione, _, corpo = dati.partition(b"\r\n\r\n")
    quanto = re.search(rb"Content-Length:\s*(\d+)", intestazione, re.I)
    atteso = int(quanto.group(1)) if quanto else 0
    while len(corpo) < atteso:
        pezzo = s.recv(2048)
        if not pezzo:
            break
        corpo += pezzo

    s.close()
    return (intestazione + b"\r\n\r\n" + corpo).decode(errors="replace")


def prova_rtsp(ip: str, codice: str, utenti: tuple[str, ...] = ("admin",)) -> str | None:
    if not apre(ip, 554, 3.0):
        print("      RTSP  ✗  la porta 554 rifiuta le connessioni")
        return None
    print("      RTSP  ✓  porta aperta")
    if not codice:
        print("            (serve il codice di verifica per provare lo stream)")
        return None

    for utente in utenti:
        for percorso in PERCORSI:
            uri = f"rtsp://{ip}:554{percorso}"
            try:
                # **Basic prima di Digest.** La telecamera annuncia Digest nella
                # sfida e poi accetta Basic: con il solo Digest, calcolato
                # correttamente e senza `qop`, rispondeva `401` a tutto.
                credenziali = base64.b64encode(f"{utente}:{codice}".encode()).decode()
                risposta = _describe(ip, uri, f"Authorization: Basic {credenziali}\r\n")
                if "401" in risposta.split("\r\n")[0]:
                    sfida = next((r for r in risposta.split("\r\n")
                                  if r.lower().startswith("www-authenticate")), "")
                    intestazione = _digest(utente, codice, "DESCRIBE", uri, sfida)
                    risposta = _describe(ip, uri, f"Authorization: {intestazione}\r\n")
                prima = risposta.split("\r\n")[0]
                segno = "✓" if " 200 " in prima else ("·" if "401" in prima else "✗")
                print(f"            {segno} {utente}@{percorso:<24} {prima}")
                if " 200 " in prima:
                    video = [r for r in risposta.split("\r\n")
                             if r.startswith(("m=", "a=x-dimensions", "a=rtpmap"))]
                    for r in video[:4]:
                        print(f"              {r}")
                    print(f"\n      → stream: rtsp://{utente}:CODICE@{ip}:554{percorso}")
                    return f"{percorso}|{utente}"
            except Exception as errore:
                print(f"            ✗ {utente}@{percorso:<24} {errore}")
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codice", default="",
                        help="codice di verifica sull'etichetta della telecamera")
    parser.add_argument("--cloud", action="store_true",
                        help="chiede anche al cloud stato e fotografia")
    parser.add_argument("indirizzi", nargs="*",
                        help="IP da provare; senza, si cercano in casa")
    scelte = parser.parse_args()

    if scelte.indirizzi:
        elenco = [(ip, "") for ip in scelte.indirizzi]
    else:
        print("Cerco le telecamere in casa (porta 8000)…")
        elenco = telecamere_in_casa()
        if not elenco:
            sys.exit("Nessuna telecamera trovata. Passa gli indirizzi a mano.")

    for ip, nome in elenco:
        print(f"\n{ip}  {nome}")
        aperte = [f"{p} ({d})" for p, d in PORTE.items() if apre(ip, p, 2.0)]
        print(f"      porte: {', '.join(aperte) or 'nessuna'}")
        # Il codice di verifica è **di quella telecamera**, non dell'impianto:
        # si cerca prima `EZVIZ_CODICE_<seriale>`, poi il generico.
        seriale = (nome.split(".")[0] or "").upper()
        codice = (scelte.codice or env(f"EZVIZ_CODICE_{seriale}")
                  or env("EZVIZ_CODICE"))
        prova_rtsp(ip, codice)

    if not scelte.cloud:
        print("\n(--cloud aggiunge stato, crittografia e prova di fotografia)")
        return

    try:
        from pyezviz import EzvizClient
    except ImportError:
        sys.exit("\nPer la parte cloud serve: pip install pyezviz")

    account, password = env("EZVIZ_ACCOUNT"), env("EZVIZ_PASSWORD")
    if not account or not password:
        sys.exit("\nMancano EZVIZ_ACCOUNT / EZVIZ_PASSWORD nel .env")

    cliente = EzvizClient(account, password, "apiieu.ezvizlife.com")
    cliente.login()
    print("\n── dal cloud ──")
    for seriale, dati in cliente.load_cameras().items():
        print(f"{seriale}  fw={dati.get('version')}  "
              f"cifrata={dati.get('encrypted')}  "
              f"notifiche={dati.get('alarm_notify')}")
        print(f"   ip dichiarato: {dati.get('local_ip')}   "
              f"(da verificare in casa: sopra)")
    cliente.close_session()


if __name__ == "__main__":
    main()
