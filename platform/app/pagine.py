"""
L'HTML dell'amministrazione: impaginazione e pagine.

Separato da [admin.py], che si occupa di sessione e instradamento. Qui dentro
non c'è nessuna decisione: si prende quello che la piattaforma sa e lo si
mostra.

Niente template engine. Le pagine sono poche e le f-string restano leggibili
da chi studia il progetto — che è uno dei vincoli di questo lavoro.
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from typing import Any

from . import capacita, compiti, cronaca, pianta, store

VOCI = [
    ("/", "Panoramica"),
    ("/dispositivi", "Dispositivi"),
    ("/attivita", "Attività"),
    ("/eventi", "Eventi"),
    ("/immagini", "Immagini"),
    ("/conoscenza", "Conoscenza"),
    ("/spesa", "Spesa"),
    ("/contenuti", "Contenuti"),
    ("/programmazione", "Programmazione"),
    ("/regole", "Regole"),
    ("/accoppiamento", "Accoppiamento"),
    ("/mappa", "Mappe"),
    ("/impostazioni", "Impostazioni"),
]

STILE = """
  :root { color-scheme: dark;
    --sfondo:#0b0d0c; --pannello:#141817; --bordo:#232a28; --linea:#2f3835;
    --testo:#e8e8e8; --tenue:#7a7a7a; --accento:#40E0D0;
    --si:#3E8E6E; --no:#8E5A3E; }
  * { box-sizing:border-box; }
  body { background:var(--sfondo); color:var(--testo); margin:0;
         font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; }
  a { color:inherit; text-decoration:none; }

  header { border-bottom:1px solid var(--bordo); background:#0e1211; }
  .barra { max-width:1080px; margin:0 auto; padding:14px 28px;
           display:flex; align-items:baseline; gap:28px; flex-wrap:wrap; }
  .marchio { color:var(--accento); font-size:20px; font-weight:600; }
  nav { display:flex; gap:22px; flex-wrap:wrap; }
  nav a { color:var(--tenue); font-size:15px; padding:4px 0; border-bottom:2px solid transparent; }
  nav a:hover { color:var(--testo); }
  nav a.attivo { color:var(--testo); border-bottom-color:var(--accento); }

  /* Su un telefono le tredici voci del menu, andando a capo, si mangiavano il
     primo terzo dello schermo: la pagina Spesa cominciava sotto la piega, e
     quella è l'unica che si usa davvero in piedi, con una mano sola, davanti a
     uno scaffale. Qui il menu diventa **una riga sola che scorre di lato** —
     resta tutto raggiungibile, ma smette di occupare l'altezza, che su un
     telefono è la cosa scarsa. `scrollbar-width:none` toglie la barretta, che
     su un touch non serve a nessuno. Sopra i 700 pixel non cambia niente. */
  @media (max-width: 700px) {
    .barra { padding:10px 16px; gap:10px; }
    nav { flex-wrap:nowrap; overflow-x:auto; gap:18px;
          scrollbar-width:none; -webkit-overflow-scrolling:touch; }
    nav::-webkit-scrollbar { display:none; }
    nav a { white-space:nowrap; }
    main { padding:20px 16px 60px; }
  }

  main { max-width:1080px; margin:0 auto; padding:34px 28px 70px; }
  h1 { font-size:26px; font-weight:600; margin:0 0 6px; }
  .sub { color:var(--tenue); margin:0 0 30px; }
  h2 { font-size:13px; font-weight:600; color:var(--tenue); margin:32px 0 12px;
       text-transform:uppercase; letter-spacing:.07em; }

  .riquadro { background:var(--pannello); border:1px solid var(--bordo);
              border-radius:10px; padding:20px 22px; }
  .griglia { display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:14px; }
  .dato { background:var(--pannello); border:1px solid var(--bordo);
          border-radius:10px; padding:16px 18px; }
  .dato .n { font-size:28px; font-weight:600; }
  .dato .e { color:var(--tenue); font-size:13px; text-transform:uppercase; letter-spacing:.06em; }

  .codice { font:600 46px/1 ui-monospace,monospace; color:var(--accento); letter-spacing:.14em; }

  table { width:100%; border-collapse:collapse; }
  th { text-align:left; font-size:12px; text-transform:uppercase; letter-spacing:.06em;
       color:var(--tenue); font-weight:600; padding:0 14px 9px 0; }
  td { padding:10px 14px 10px 0; border-top:1px solid var(--bordo); vertical-align:top; }
  tr:hover td { background:#171c1b; }
  td.q, .q { color:#9a9a9a; font:13px ui-monospace,monospace; }
  .nowrap { white-space:nowrap; }
  .si { color:var(--si); } .no { color:var(--no); }
  .azione { color:var(--accento); font:13px ui-monospace,monospace; }
  .vuoto { color:#6a6a6a; font-style:italic; }

  .etichetta { display:inline-block; font:12px ui-monospace,monospace; padding:2px 8px;
               border:1px solid var(--linea); border-radius:20px; color:#b9b9b9; margin:0 5px 5px 0; }
  .movimento { border-color:#3a5d55; color:#7fd8c6; }

  button { background:#1e2523; color:var(--testo); border:1px solid var(--linea);
           border-radius:7px; padding:9px 16px; font-size:14px; cursor:pointer; }
  button:hover { background:#26302d; }
  button.pericolo { border-color:#5d3a34; color:#e0a08e; }
  button.pericolo:hover { background:#2a1e1c; }
  input { background:var(--sfondo); color:var(--testo); border:1px solid var(--linea);
          border-radius:7px; padding:9px 12px; font-size:15px; }
  form.riga { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }

  details { margin-top:14px; }
  summary { cursor:pointer; color:var(--tenue); font-size:14px; }
  textarea { background:var(--sfondo); color:var(--testo); border:1px solid var(--linea);
             border-radius:7px; padding:10px 12px; font:15px/1.6 inherit; width:100%;
             box-sizing:border-box; resize:vertical; }
  .nota { border:1px solid var(--bordo); border-radius:9px; padding:14px 16px; margin-bottom:12px; }
  .nota h3 { margin:0 0 4px; font-size:16px; }
  .nota p { margin:0; white-space:pre-wrap; color:var(--tenue); font-size:14px; line-height:1.6; }
  .nota .testa { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }

  .foto { display:grid; grid-template-columns:repeat(auto-fill,minmax(210px,1fr));
          gap:12px; }
  .foto figure { margin:0; border:1px solid var(--bordo); border-radius:9px; overflow:hidden;
                 background:#0b0d0c; }
  .foto img { display:block; width:100%; height:150px; object-fit:cover; }
  .foto figcaption { padding:8px 10px; font-size:12px; color:var(--tenue); line-height:1.5; }
  .riga-foto { display:flex; justify-content:space-between; align-items:center; gap:8px; }
  button.minuto { padding:2px 8px; font-size:11px; border-color:#5d3a34; color:#e0a08e; }
  button.minuto:hover { background:#2a1e1c; }
  /* Due pulsanti nella stessa cella: sospendi e elimina. In colonna su
     schermo stretto, perché una riga di tabella non si allarga. */
  .gesti { display:flex; gap:6px; flex-wrap:wrap; }
  /* Un compito sospeso **si vede che è sospeso**: altrimenti l'orario resta
     lì scritto e si legge come «stanotte alle tre partirà», che è l'opposto. */
  .sospeso { opacity:.55; }
  .sospeso .ora { text-decoration:line-through; }

  pre { background:#0b0d0c; border:1px solid var(--bordo); border-radius:8px;
        padding:14px; overflow-x:auto; font:12px/1.5 ui-monospace,monospace; color:#b9b9b9; }
"""


# ── utilità ────────────────────────────────────────────────────────────────

def e(testo: Any) -> str:
    return html.escape(str(testo)) if testo is not None else ""


def quando(iso: str | None) -> str:
    if not iso:
        return "mai"
    return datetime.fromisoformat(iso).astimezone().strftime("%d/%m %H:%M:%S")


def da_quanto(iso: str | None) -> str:
    if not iso:
        return "mai visto"
    delta = datetime.now(datetime.fromisoformat(iso).tzinfo) - datetime.fromisoformat(iso)
    secondi = int(delta.total_seconds())
    if secondi < 90:
        return f"{secondi} secondi fa"
    if secondi < 5400:
        return f"{secondi // 60} minuti fa"
    if secondi < 172800:
        return f"{secondi // 3600} ore fa"
    return f"{secondi // 86400} giorni fa"


# ── il segno ───────────────────────────────────────────────────────────────

#: L'icona del sistema: una casa, e dentro un nodo con tre collegamenti.
#:
#: Dice il nome senza scriverlo — *domus* la casa, *mind* quello che ci sta
#: dentro — e regge la sola dimensione che conta davvero, i sedici punti della
#: linguetta del browser, dove qualunque disegno più fine diventa una macchia.
#:
#: Il nodo è ritagliato con una **maschera** invece che dipinto di scuro: così
#: è trasparente, e l'icona resta leggibile sia su una linguetta chiara sia su
#: una scura, senza avere due versioni da tenere allineate.
FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<mask id="m">'
    '<path d="M16 3 L30 14 L30 29 L2 29 L2 14 Z" fill="#fff"/>'
    '<circle cx="16" cy="19" r="3.4" fill="#000"/>'
    '<path d="M16 19 L9 13 M16 19 L23 13 M16 19 L16 27" '
    'stroke="#000" stroke-width="2.2" stroke-linecap="round"/>'
    '<circle cx="9" cy="13" r="2.2" fill="#000"/>'
    '<circle cx="23" cy="13" r="2.2" fill="#000"/>'
    '<circle cx="16" cy="27" r="2.2" fill="#000"/>'
    '</mask>'
    '<rect width="32" height="32" fill="#40E0D0" mask="url(#m)"/>'
    '</svg>'
)

ICONA = '<link rel="icon" href="/favicon.svg" type="image/svg+xml">'


def layout(titolo: str, attivo: str, corpo: str, aggiorna_ogni: int = 0) -> str:
    voci = "".join(
        f'<a href="{p}" class="{"attivo" if p == attivo else ""}">{t}</a>'
        for p, t in VOCI
    )
    # Una pagina che si ricarica da sé, dove serve. Vedi [attivita]: il pulsante
    # per fermare un piano non può stare su una pagina che va aggiornata a mano.
    ricarica = (f'\n<meta http-equiv="refresh" content="{aggiorna_ogni}">'
                if aggiorna_ogni else "")
    return f"""<!doctype html><html lang="it"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{ricarica}
<title>{e(titolo)} — DomusMind</title>{ICONA}<style>{STILE}</style>
<header><div class="barra">
  <a href="/" class="marchio">DomusMind</a>
  <nav>{voci}</nav>
  {_segno_ambito()}
</div></header>
<main>{corpo}</main></html>"""


def _segno_ambito() -> str:
    """
    Un segno in testa a ogni pagina **quando l'ambito non è quello normale**.

    In ambito locale il robot ha smesso di sapere cose che sa: dalla cucina non
    risponde più su niente d'altro. È una modalità che un piano può accendere
    la mattina e lasciare accesa, e senza un segno visibile ci si arriva davanti
    settimane dopo chiedendosi perché il robot è diventato smemorato.

    Quando è globale non compare niente: si annuncia quello che devia, non il
    caso normale, se no il segno diventa arredamento e smette di dire qualcosa.
    """
    if store.ambito() == store.AMBITO_GLOBALE:
        return ""
    return ('<a href="/impostazioni" class="etichetta" '
            'style="border-color:#5d3a34;color:#e0a08e;margin-left:auto">'
            'ambito locale</a>')


# ── pagine ─────────────────────────────────────────────────────────────────

def login(errore: str | None) -> str:
    avviso = '<p style="color:#E08040;margin-top:0">Credenziali non valide.</p>' if errore else ""
    return f"""<!doctype html><html lang="it"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Accesso — DomusMind</title>{ICONA}<style>{STILE}</style>
<main style="max-width:380px;margin-top:13vh">
  <p class="marchio" style="font-size:26px">DomusMind</p>
  <p class="sub">Amministrazione</p>
  <div class="riquadro">{avviso}
    <form method="post" action="/login">
      <p><input name="username" placeholder="Utente" value="admin" style="width:100%"></p>
      <p><input name="password" type="password" placeholder="Password" style="width:100%" autofocus></p>
      <button type="submit">Entra</button>
    </form>
  </div>
</main></html>"""


def panoramica(
    dispositivi: list[dict],
    interazioni: list[dict],
    totale_interazioni: int,
    modello: tuple[bool, str],
) -> str:
    attivi = sum(1 for d in dispositivi if d["manifest"])
    capacita = sum(
        len(json.loads(d["manifest"])["capabilities"]) for d in dispositivi if d["manifest"]
    )
    ok, nome_modello = modello

    corpo = f"""
  <h1>Panoramica</h1>
  <p class="sub">Piattaforma agentica per agenti fisici</p>

  <div class="griglia">
    <div class="dato"><div class="n">{len(dispositivi)}</div><div class="e">Dispositivi</div></div>
    <div class="dato"><div class="n">{attivi}</div><div class="e">Con manifest</div></div>
    <div class="dato"><div class="n">{capacita}</div><div class="e">Capacità totali</div></div>
    <div class="dato"><div class="n">{totale_interazioni}</div><div class="e">Interazioni</div></div>
  </div>

  <h2>Modello linguistico</h2>
  <div class="riquadro">
    <span class="{'si' if ok else 'no'}">●</span>
    <span class="q">{e(nome_modello)}</span>
    — {'in memoria e pronto' if ok else '<span class="no">non raggiungibile</span>'}
  </div>

  <h2>Ultime interazioni</h2>
  <div class="riquadro">{_tabella_interazioni(interazioni[:8], mostra_dispositivo=True)}
    <p style="margin:16px 0 0"><a href="/attivita" class="q">Vedi tutte →</a></p>
  </div>"""
    return layout("Panoramica", "/", corpo)


def elenco_dispositivi(dispositivi: list[dict]) -> str:
    if dispositivi:
        righe = "".join(
            f"""<tr>
              <td><a href="/dispositivi/{e(d['device_id'])}">
                    <strong>{e(d['name'] or d['device_id'])}</strong></a><br>
                  <span class="q">{e(d['device_id'])} · {e(d['kind'])}</span></td>
              <td class="nowrap">{e(da_quanto(d['last_seen_at']))}<br>
                  <span class="q">{e(quando(d['last_seen_at']))}</span></td>
              <td class="q nowrap">{e(d['last_seen_ip'] or '—')}</td>
              <td>{_capacita_in_breve(d)}</td>
            </tr>"""
            for d in dispositivi
        )
    else:
        righe = ('<tr><td colspan="4" class="vuoto">Nessun dispositivo. '
                 'Vai su <a href="/accoppiamento" style="color:#40E0D0">Accoppiamento</a>.</td></tr>')

    corpo = f"""
  <h1>Dispositivi</h1>
  <p class="sub">Gli agenti fisici registrati sulla piattaforma</p>
  <div class="riquadro"><table>
    <tr><th>Dispositivo</th><th>Ultimo contatto</th><th>Indirizzo</th><th>Sa fare</th></tr>
    {righe}
  </table></div>"""
    return layout("Dispositivi", "/dispositivi", corpo)


def scheda_dispositivo(
    d: dict,
    interazioni: list[dict],
    immagini: list[dict],
    eventi: list[dict],
    stato: dict,
    sparirebbe: dict[str, int] | None = None,
    errore: str | None = None,
) -> str:
    manifest = json.loads(d["manifest"]) if d["manifest"] else None
    revocata = d["api_key"].startswith("revocata:")

    if manifest is None:
        contenuto_manifest = ('<div class="riquadro vuoto">Il dispositivo non ha ancora '
                              'inviato il proprio manifest.</div>')
    else:
        contenuto_manifest = _dettaglio_manifest(manifest)

    # **Si dice quanto sta per sparire, prima.** Una cancellazione che non lo
    # dichiara è una cancellazione che si fa per sbaglio: «togli il
    # dispositivo di prova» e se ne vanno cinquecento eventi di un altro.
    NOMI = {"events": "eventi", "images": "fotografie",
            "interactions": "interazioni", "knowledge": "note",
            "tasks": "compiti programmati", "mappe": "mappe",
            "comandi": "comandi", "regole": "regole che lo nominano"}
    voci = [f"<li><strong>{n}</strong> {NOMI.get(t, t)}</li>"
            for t, n in (sparirebbe or {}).items()]
    cosa_se_ne_va = (
        f"<p>Se ne andranno anche:</p><ul>{''.join(voci)}</ul>" if voci
        else "<p class=\"q\">Non ha lasciato dati: se ne va solo la sua riga.</p>"
    )
    avviso_errore = (f'<p class="no" style="margin-top:0"><strong>{e(errore)}</strong></p>'
                     if errore else "")

    corpo = f"""
  <p class="q"><a href="/dispositivi">← Dispositivi</a></p>
  <h1>{e(d['name'] or d['device_id'])}</h1>
  <p class="sub">{e(d['device_id'])} · {e(d['kind'])}</p>

  <div class="griglia">
    <div class="dato"><div class="n" style="font-size:19px">{e(da_quanto(d['last_seen_at']))}</div>
         <div class="e">Ultimo contatto</div></div>
    <div class="dato"><div class="n" style="font-size:19px">{e(d['last_seen_ip'] or '—')}</div>
         <div class="e">Indirizzo</div></div>
    <div class="dato"><div class="n" style="font-size:19px">{e(quando(d['paired_at']))}</div>
         <div class="e">Accoppiato il</div></div>
    <div class="dato"><div class="n" style="font-size:19px" class="{'no' if revocata else 'si'}">
           {'revocata' if revocata else 'valida'}</div>
         <div class="e">Chiave</div></div>
  </div>

  {contenuto_manifest}

  {_stato_adesso(stato)}

  <h2>Ultimi eventi</h2>
  <div class="riquadro">{_tabella_eventi(eventi)}</div>

  <h2>Ultime fotografie</h2>
  {_galleria(immagini, mostra_dispositivo=False, torna=f"/dispositivi/{d['device_id']}")}

  <h2>Ultime interazioni di questo dispositivo</h2>
  <div class="riquadro">{_tabella_interazioni(interazioni, mostra_dispositivo=False)}</div>

  <h2>Manutenzione</h2>
  <div class="riquadro">
    <p style="margin-top:0">Revocare la chiave <strong>non cancella il dispositivo</strong>:
      identità, manifest e storia restano. Il robot smette però di essere autenticato
      finché non lo si riaccoppia con un codice nuovo.</p>
    <form method="post" action="/dispositivi/{e(d['device_id'])}/revoca"
          onsubmit="return confirm('Il robot smetterà di funzionare finché non lo riaccoppi. Procedere?')">
      <button type="submit" class="pericolo">Revoca la chiave</button>
    </form>
  </div>

  <h2>Eliminare il dispositivo</h2>
  <div class="riquadro">
    {avviso_errore}
    <p style="margin-top:0">Se questo dispositivo non serve più, lo si può
      togliere del tutto. <strong>Non c'è un cestino</strong>: se ne va insieme
      a tutto quello che ha lasciato.</p>
    {cosa_se_ne_va}
    <form method="post" action="/dispositivi/{e(d['device_id'])}/elimina">
      <p class="q" style="margin-bottom:6px">Per confermare, riscrivi
        <code>{e(d['device_id'])}</code>:</p>
      <input type="text" name="conferma" autocomplete="off" spellcheck="false"
             placeholder="{e(d['device_id'])}"
             style="padding:8px 11px;font-size:15px;min-width:280px">
      <button type="submit" class="pericolo">Elimina per sempre</button>
    </form>
  </div>"""
    return layout(d["name"] or d["device_id"], "/dispositivi", corpo)


def _galleria(immagini: list[dict], mostra_dispositivo: bool, torna: str) -> str:
    """
    Le miniature sono le immagini vere ridimensionate dal browser.

    Non generiamo miniature separate: il robot manda già al massimo 1280 px di
    lato, qualche decina di kilobyte. Una pipeline di thumbnail sarebbe codice
    da mantenere per risparmiare niente.
    """
    if not immagini:
        return '<div class="riquadro vuoto">Nessuna fotografia.</div>'

    riquadri = []
    for i in immagini:
        misura = f"{i['width']}×{i['height']}" if i["width"] else "—"
        chi = f"{e(i['device_id'])} · " if mostra_dispositivo else ""
        riquadri.append(
            f'''<figure>
                 <a href="/immagini/{i['id']}.jpg" target="_blank">
                   <img src="/immagini/{i['id']}.jpg" alt="foto {i['id']}" loading="lazy"></a>
                 <figcaption>
                   <div>{chi}{e(quando(i['at']))}</div>
                   <div class="riga-foto">
                     <span>{misura} · {i['bytes'] // 1024} KB</span>
                     <form method="post" action="/immagini/{i['id']}/elimina"
                           onsubmit="return confirm('Eliminare questa fotografia? Non si torna indietro.')">
                       <input type="hidden" name="torna" value="{e(torna)}">
                       <button type="submit" class="minuto">Elimina</button>
                     </form>
                   </div>
                 </figcaption>
               </figure>'''
        )
    return '<div class="foto">' + "".join(riquadri) + "</div>"


def immagini(per_dispositivo: list[tuple[dict, list[dict]]], totale: int) -> str:
    """
    Una sezione per agente, non un mucchio unico.

    Con un robot solo la differenza non si vede; con la telecamera in cucina e
    il robot che gira per casa, un elenco in ordine di tempo mescolerebbe punti
    di vista diversi e la domanda «cosa ha visto il robot» non avrebbe più una
    risposta a colpo d'occhio.
    """
    if not per_dispositivo:
        sezioni = '<div class="riquadro vuoto">Nessuna fotografia.</div>'
    else:
        sezioni = "".join(
            f"""
  <h2><a href="/dispositivi/{e(d['device_id'])}">{e(d['name'] or d['device_id'])}</a>
      <span class="q">· {len(foto)}</span></h2>
  {_galleria(foto, mostra_dispositivo=False, torna='/immagini')}"""
            for d, foto in per_dispositivo
        )

    corpo = f"""
  <h1>Immagini</h1>
  <p class="sub">Le fotografie scattate dagli agenti — {totale} conservate,
     tutte sul disco di casa</p>
  {sezioni}"""
    return layout("Immagini", "/immagini", corpo)


def _selettore_luogo(nome: str, luoghi: list[str], scelto: str | None = None,
                     vuoto: str = "in ogni luogo") -> str:
    """
    Il menu dei posti, preso dalla mappa e mai scritto a mano.

    Un luogo battuto a mano che non combacia con la mappa produce una nota che
    esiste e non arriva mai — e non lo dice. Lo stesso motivo per cui il robot
    rilegge la mappa prima di muoversi invece di fidarsi del nome.
    """
    voci = f'<option value="">{e(vuoto)}</option>' + "".join(
        f'<option value="{e(l)}"{" selected" if l == scelto else ""}>{e(l)}</option>'
        for l in luoghi
    )
    return f'<select name="{nome}" style="{SELETTORE}">{voci}</select>'


def _luogo_in_chiaro(dove: str | None, luoghi: list[str]) -> str:
    """
    Dove vale una cosa, e **se quel posto esiste ancora**.

    Una stanza rinominata sulla mappa lascia dietro di sé note che non si
    attiveranno più. Sparire in silenzio sarebbe il comportamento peggiore: qui
    si vedono, marcate.
    """
    if not dove:
        return "in ogni luogo"
    if dove in luoghi:
        return e(dove)
    return f'<span class="no">{e(dove)} — non è più sulla mappa</span>'


def conoscenza(note: list[dict], dispositivi: list[dict],
               luoghi: list[str] | None = None) -> str:
    """
    La base di conoscenza, che per ora è un elenco di note scritte a mano.

    Niente indici, niente ricerca semantica: le note vengono messe **tutte**
    nel prompt a ogni domanda. Finché stanno in poche pagine è la soluzione
    giusta — un modello con una finestra ampia le legge per intero, e non c'è
    nessun recupero che possa sbagliare a scegliere il pezzo rilevante. Il
    recupero servirà quando saranno troppe per entrarci: allora, non prima.
    """
    if note:
        elenco = "".join(
            f"""
  <div class="nota">
    <div class="testa">
      <h3>{e(n['titolo'])}</h3>
      <form method="post" action="/conoscenza/{n['id']}/elimina"
            onsubmit="return confirm('Eliminare questa nota?')">
        <button type="submit" class="minuto">Elimina</button>
      </form>
    </div>
    <p>{e(n['testo'])}</p>
    <p class="q" style="margin-top:8px">{
        'tutti i dispositivi' if not n['device_id'] else e(n['device_id'])
    } · {_luogo_in_chiaro(n.get('dove'), luoghi or [])} · {e(quando(n['at']))}</p>
  </div>"""
            for n in note
        )
    else:
        elenco = ('<div class="riquadro vuoto">Nessuna nota. Il robot sa solo '
                  'quello che sa il modello — e su casa tua non sa niente.</div>')

    opzioni = '<option value="">Tutti i dispositivi</option>' + "".join(
        f'<option value="{e(d["device_id"])}">{e(d["name"] or d["device_id"])}</option>'
        for d in dispositivi
    )

    corpo = f"""
  <h1>Conoscenza</h1>
  <p class="sub">Quello che il robot deve sapere di questa casa e di chi ci vive.
     Viene messo davanti a ogni domanda, con l'istruzione di non inventare
     quello che qui non è scritto.</p>

  {elenco}

  <h2>Aggiungi una nota</h2>
  <div class="riquadro">
    <form method="post" action="/conoscenza">
      <p style="margin-top:0"><input name="titolo" placeholder="Integratori del mattino"
         style="width:100%; box-sizing:border-box" required></p>
      <p><textarea name="testo" rows="5" required
         placeholder="Ogni mattina alle otto: magnesio, vitamina D, omega 3."></textarea></p>
      <p class="q">Vale per: <select name="device_id" style="{SELETTORE}">{opzioni}</select>
         &nbsp; e in: {_selettore_luogo("dove", luoghi or [])}</p>
      <button type="submit">Aggiungi</button>
    </form>
  </div>"""
    return layout("Conoscenza", "/conoscenza", corpo)


GIORNI_NOMI = [("1", "lun"), ("2", "mar"), ("3", "mer"), ("4", "gio"),
               ("5", "ven"), ("6", "sab"), ("7", "dom")]

SELETTORE = ('background:var(--sfondo); color:var(--testo); '
             'border:1px solid var(--linea); border-radius:7px; padding:8px')

# Dentro una scheda `.nota` i paragrafi hanno margine zero, e un modulo che sta
# lì dentro si accartoccia. Lo spazio va rimesso a mano perché lo stesso modulo
# compare in due posti — nella scheda e in un riquadro — e deve avere l'aria
# uguale in tutti e due.
RIGA_MODULO = "margin:0 0 12px"


def spesa(voci: list[dict]) -> str:
    """
    La lista della spesa, pensata **per un telefono in mano**.

    È l'unica pagina di questa amministrazione che non si guarda seduti a una
    scrivania, e si vede da tre scelte che altrove sarebbero sbagliate:

    * il campo per aggiungere sta **in cima**, non in fondo come nelle altre
      pagine, perché su una lista della spesa si scrive molto più spesso di
      quanto si legga, e la cosa che si fa più spesso non si va a cercare in
      fondo. (Perché fosse vero anche *visivamente* è servita una seconda
      correzione: il menu a tredici voci, andando a capo, copriva il primo
      terzo dello schermo e spingeva questo campo sotto la piega. Da lì la
      media query in `STILE`. Una pagina pensata per il telefono dentro un
      impaginato pensato per lo schermo grande non eredita gratis la
      maneggevolezza: va verificata guardandola.)
    * `autofocus` e `autocomplete="off"`: si apre la pagina già pronti a
      scrivere, e il telefono non propone la spesa della settimana scorsa;
    * il bottone per togliere è **largo**, non un «minuto» come le altre
      eliminazioni. Si preme con il pollice, spesso con una mano sola, e
      l'altra mano regge un carrello.

    Niente conferma sul singolo «tolto»: è la condizione numero due del terzo
    gradino: si disfa riscrivendolo. Una conferma su un'azione che si disfa in
    due secondi è attrito senza niente in cambio. Su «svuota» invece la
    conferma c'è, perché quella **non** si disfa, ed è la stessa ragione per cui
    il modello non ce l'ha.
    """
    if voci:
        righe = "".join(
            f"""
  <div class="riquadro" style="display:flex;align-items:center;gap:12px;
       margin-bottom:8px;padding:10px 14px">
    <span style="flex:1;font-size:17px">{e(v['cosa'])}</span>
    <form method="post" action="/spesa/togli" style="margin:0">
      <input type="hidden" name="cosa" value="{e(v['cosa'])}">
      <button type="submit" style="padding:8px 18px">Preso</button>
    </form>
  </div>"""
            for v in voci
        )
        coda = f"""
  <form method="post" action="/spesa/svuota" style="margin-top:18px"
        onsubmit="return confirm('Buttare via tutte e {len(voci)} le voci? Non si torna indietro.')">
    <button type="submit" class="minuto">Svuota la lista</button>
  </form>"""
    else:
        righe = ('<div class="riquadro vuoto">La lista è vuota. '
                 'Puoi aggiungere qui, o dirlo al robot.</div>')
        coda = ""

    corpo = f"""
  <h1>Spesa</h1>

  <div class="riquadro" style="margin-bottom:18px">
    <form method="post" action="/spesa/aggiungi" style="display:flex;gap:8px">
      <input name="cose" placeholder="latte, pane, uova" autofocus autocomplete="off"
             style="flex:1;box-sizing:border-box;font-size:17px;padding:10px" required>
      <button type="submit" style="padding:10px 20px">Aggiungi</button>
    </form>
    <p class="q" style="margin:8px 0 0">Più cose in una volta, separate da virgola.</p>
  </div>

  {righe}
  {coda}

  <p class="sub" style="margin-top:22px">La stessa lista che il robot legge e
     scrive a voce: «segnati che è finito il latte», «cosa manca?», «togli il
     pane». È l'unica cosa che il modello può modificare da solo, e può farlo
     perché resta in casa, si disfa dicendo il contrario, e si vede — questa
     pagina è il «si vede».</p>"""
    return layout("Spesa", "/spesa", corpo)


def _giorni_in_chiaro(giorni: str) -> str:
    if giorni == "1234567":
        return "tutti i giorni"
    if giorni == "12345":
        return "da lunedì a venerdì"
    return ", ".join(nome for codice, nome in GIORNI_NOMI if codice in giorni)


def _stato_adesso(stato: dict) -> str:
    """
    Cosa il dispositivo sta facendo in questo momento, riferito da lui.

    `detection_active` non è un dato tecnico fra gli altri: dice se in questa
    casa c'è una telecamera che sta guardando. Chi ci vive deve poterlo
    verificare in qualunque momento, senza chiedere a nessuno — ed è per questo
    che sta in cima alla pagina e non dentro il manifest.

    Ma «acceso» da solo **non è la stessa cosa di «sta guardando»**, e per un
    po' questa pagina ha detto la seconda mostrando la prima: una telecamera
    con il flusso fermo si annunciava esattamente come una che guarda una casa
    vuota. Ora il conteggio dei fotogrammi arriva insieme, e la riga dice
    quello che sa invece di quello che spera.
    """
    if not stato:
        return ""

    # Questi due non hanno una riga loro: sono la prova di `detection_active`,
    # e separati da lui non vogliono dire niente.
    fotogrammi = stato.get("fotogrammi")
    fermo_da = stato.get("flusso_fermo_da_s")

    def rilevamento(acceso: bool) -> str:
        if not acceso:
            return ('<span class="si">●</span> Rilevamento di presenza '
                    '<strong>spento</strong>')
        if fermo_da is not None or fotogrammi == 0:
            quanto = f" da {e(fermo_da)} secondi" if fermo_da is not None else ""
            return ('<span class="no">●</span> Rilevamento di presenza '
                    '<strong>acceso, ma non arriva nessun fotogramma</strong>'
                    f'{quanto} — il flusso è fermo, non la casa')
        quanti = (f' ({e(fotogrammi)} fotogrammi nell\'ultimo giro)'
                  if fotogrammi is not None else "")
        return ('<span class="no">●</span> Rilevamento di presenza '
                f'<strong>acceso — la telecamera sta guardando</strong>{quanti}')

    def voce(chiave: str, valore: Any) -> str:
        if chiave == "location":
            # «Non lo so» è una risposta, e va mostrata come tale: lasciare la
            # riga vuota o l'ultima stanza nota racconterebbe una cosa falsa a
            # chi guarda la pagina per sapere dov'è il robot adesso.
            return (
                f'<span class="q">dove si trova</span> <strong>{e(valore)}</strong>'
                if valore
                else '<span class="q">dove si trova</span> '
                     '<em>non lo sa — si sta muovendo o è stato spostato</em>'
            )
        if chiave == "batteria":
            return f'<span class="q">batteria</span> {e(valore)}%'
        if chiave == "in_carica":
            return f'<span class="q">alimentazione</span> ' + (
                "in carica" if valore else "a batteria"
            )
        if chiave == "detection_active":
            return rilevamento(bool(valore))
        return f'<span class="q">{e(chiave)}</span> {e(valore)}'

    righe = "<br>".join(
        voce(k, v) for k, v in stato.items()
        if k not in ("fotogrammi", "flusso_fermo_da_s")
    )
    return f'<h2>Adesso</h2><div class="riquadro">{righe}</div>'


def _tabella_eventi(eventi: list[dict]) -> str:
    """
    Cosa il dispositivo ha notato. **Nessuna immagine, mai.**

    Un evento dice che qualcosa è successo; se serve vedere si scatta una foto,
    che è un'azione separata e tracciata. È la distinzione che permette a una
    telecamera di sorvegliare una casa senza trasmettere quello che vede.
    """
    if not eventi:
        return '<span class="vuoto">Nessun evento segnalato.</span>'

    righe = "".join(
        f"<tr><td class=\"nowrap q\">{e(quando(ev['at']))}</td>"
        f"<td><span class=\"etichetta\">{e(ev['tipo'])}</span></td>"
        f"<td class=\"azione\">{e(ev['dati'] or '')}</td></tr>"
        for ev in eventi
    )
    return f"<table><tr><th>Quando</th><th>Evento</th><th>Dettagli</th></tr>{righe}</table>"


def _passi_in_riga(passi_json: str) -> str:
    """
    Il piano in una riga, per chi lo scorre in elenco.

    **I passi di controllo non si mostrano.** Erano scritti come tutti gli
    altri, e un piano ramificato si leggeva così:

        attendi_persona(60) → _ramo(qualcuno, 10) → chiedi_si_o_no(…)
        → _ramo(si, 2) → say(…) → _salta(5) → _ramo(no, 2) → …

    cioè la forma compilata, numeri di salto compresi. È roba del compilatore, e
    mostrarla a chi usa il sistema rovescia proprio la scelta per cui il
    linguaggio esiste: si scrive e si rilegge italiano indentato, e la lista
    piatta non deve uscire da dentro.

    Al loro posto, dove un piano decide o si ripete, si dice **in parole** che
    lo fa. Chi vuole vedere i rami apre «Modifica» e li trova indentati, com'era
    stato scritto.
    """
    try:
        passi = json.loads(passi_json)
    except (json.JSONDecodeError, TypeError):
        return "(piano illeggibile)"

    pezzi = [
        f"{p['name']}({', '.join(str(v) for v in p.get('arguments', {}).values())})"
        for p in passi if not capacita.e_di_controllo(p.get("name", ""))
    ]
    riga = " → ".join(pezzi)

    note = []
    if any(p["name"] == "_sempre" for p in passi):
        note.append("si ripete")
    if any(p["name"] == "_ramo" for p in passi):
        note.append("con domande e risposte")
    return riga + (f"  ({', '.join(note)})" if note else "")


def _passi_in_testo(passi_json: str) -> str:
    """
    I passi salvati, riscritti nella forma in cui erano stati battuti.

    È l'inverso di [compiti.leggi_passi], e sta qui perché serve solo a
    riempire una casella di testo. Se il JSON è rotto si torna vuoti invece di
    inventare: meglio un modulo vuoto, che si vede, di un piano finto che
    sovrascriverebbe quello vero al primo salvataggio.

    Un caso non torna indietro: un argomento che contiene un a capo — che dal
    modulo non si può scrivere, ma un piano dettato al modello sì. Diventa due
    righe, e la seconda al salvataggio verrà rifiutata con «nessuno sa fare
    …». Sbaglia rumorosamente e non rovina niente, che è il modo giusto di
    sbagliare qui.
    """
    try:
        return compiti.scrivi_passi(json.loads(passi_json))
    except (json.JSONDecodeError, TypeError, KeyError):
        return ""


def _marca_sospeso(attivo: Any) -> str:
    """
    L'etichetta accanto all'orario di un compito spento.

    Sta in una funzione e non dentro la f-string perché lì dentro le virgolette
    non ci stanno: il marcatore va scritto una volta sola, non fatto entrare a
    forza dove non entra.
    """
    return "" if attivo else ' <span class="q">sospeso</span>'


def _tabella_compiti(compiti: list[dict]) -> str:
    if not compiti:
        return ('<div class="riquadro vuoto">Nessun compito programmato. '
                'Il robot fa solo quello che gli si chiede a voce.</div>')

    righe = "".join(
        f"<tr class=\"{'' if c['attivo'] else 'sospeso'}\">"
        f"<td><strong class=\"ora\">{e(c['ora'])}</strong>"
        f"{_marca_sospeso(c['attivo'])}<br>"
        f"<span class=\"q\">{e(_giorni_in_chiaro(c['giorni']))}</span></td>"
        f"<td><strong>{e(c['piano_nome'])}</strong><br>"
        f"<span class=\"azione\">{e(_passi_in_riga(c['piano_passi']))}</span></td>"
        f"<td class=\"q nowrap\">{e(c['device_id'])}</td>"
        f"<td class=\"q nowrap\">{e(quando(c['eseguito_il'])) if c['eseguito_il'] else '—'}"
        f"<br><span class=\"q\">{e(c['esito'] or '')}</span></td>"
        # **Sospendere prima di cancellare.** Un compito spento conserva
        # orario, giorni e piano; cancellarlo per farlo tacere una settimana
        # obbliga a riscriverli a memoria. Il pulsante per spegnere viene
        # prima, ed è quello senza conferma: è il gesto reversibile.
        f"<td><div class=\"gesti\">"
        f"<form method=\"post\" action=\"/programmazione/compiti/{c['id']}/commuta\">"
        f"<button type=\"submit\" class=\"minuto\">"
        f"{'Sospendi' if c['attivo'] else 'Riattiva'}</button></form>"
        f"<form method=\"post\" action=\"/programmazione/compiti/{c['id']}/elimina\" "
        f"onsubmit=\"return confirm('Eliminare questa programmazione?')\">"
        f"<button type=\"submit\" class=\"minuto\">Elimina</button></form>"
        f"</div></td>"
        f"</tr>"
        for c in compiti
    )
    return ('<div class="riquadro"><table><tr><th>Quando</th><th>Cosa</th><th>Chi</th>'
            '<th>Ultima esecuzione</th><th></th></tr>' + righe + "</table></div>")


def _opzioni_piani(piani: list[dict], dispositivi: list[dict]) -> str:
    """
    L'elenco dei piani, con accanto **chi li sa eseguire**.

    Senza JavaScript i due menu — quale piano, su quale dispositivo — non si
    possono filtrare a vicenda mentre si sceglie. Scriverlo nell'etichetta è il
    modo più semplice di rendere visibile l'accoppiamento giusto *prima* di
    premere il pulsante; e chi lo ignora viene comunque fermato al salvataggio,
    con scritto cosa manca.
    """
    voci = []
    for p in piani:
        capaci = compiti.esecutori(_passi_di(p["passi"]), dispositivi)
        chi = ", ".join(d["name"] or d["device_id"] for d in capaci) or "nessuno"
        voci.append(f'<option value="{p["id"]}">{e(p["nome"])} — {e(chi)}</option>')
    return "".join(voci)


def _modulo_programmazione(piani: list[dict], dispositivi: list[dict]) -> str:
    """Il modulo esiste solo se c'è qualcosa da programmare e qualcuno a cui darlo."""
    if not piani:
        return ('<div class="riquadro"><p style="margin:0" class="q">'
                'Prima serve almeno un piano, qui sotto.</p></div>')
    if not dispositivi:
        return ('<div class="riquadro"><p style="margin:0" class="q">'
                'Nessun dispositivo accoppiato.</p></div>')

    opzioni_piani = _opzioni_piani(piani, dispositivi)
    opzioni_dispositivi = "".join(
        f'<option value="{e(d["device_id"])}">{e(d["name"] or d["device_id"])}</option>'
        for d in dispositivi
    )
    caselle = "".join(
        f'<label style="margin-right:12px"><input type="checkbox" name="giorni" '
        f'value="{codice}" checked> {nome}</label>'
        for codice, nome in GIORNI_NOMI
    )

    return (
        '<div class="riquadro"><form method="post" action="/programmazione/compiti">'
        f'<p class="q">Piano <select name="plan_id" style="{SELETTORE}">{opzioni_piani}</select>'
        f'&nbsp; sul dispositivo <select name="device_id" style="{SELETTORE}">'
        f'{opzioni_dispositivi}</select>'
        '&nbsp; alle <input name="ora" type="text" value="08:00" size="5"></p>'
        f'<p class="q">{caselle}</p>'
        '<button type="submit">Programma</button></form></div>'
    )


def _modulo_piano(azione: str, nome: str, descrizione: str, passi: str,
                  bottone: str, errore: str | None = None) -> str:
    """
    Il modulo di un piano: lo stesso per scriverne uno nuovo e per correggerne
    uno che c'è già.

    Uno solo di proposito. Due moduli quasi uguali si sarebbero allontanati alla
    prima aggiunta di un campo, e chi corregge un piano si troverebbe davanti una
    schermata diversa da quella in cui l'ha scritto.
    """
    avviso = (f'<p style="{RIGA_MODULO}"><span class="no">{e(errore)}</span></p>'
              if errore else "")
    righe = max(4, passi.count("\n") + 2)
    return (
        f'{avviso}<form method="post" action="{azione}">'
        f'<p style="{RIGA_MODULO}"><input name="nome" value="{e(nome)}"'
        ' placeholder="Promemoria delle medicine" style="width:100%" required></p>'
        f'<p style="{RIGA_MODULO}"><input name="descrizione" value="{e(descrizione)}"'
        ' placeholder="A cosa serve (facoltativo)" style="width:100%"></p>'
        f'<p style="{RIGA_MODULO}"><textarea name="passi" rows="{righe}" required'
        ' placeholder="goto_location: cucina'
        f'&#10;say: È ora di prendere le medicine&#10;capture_image">{e(passi)}</textarea></p>'
        f'<button type="submit">{bottone}</button></form>'
    )


def _passi_di(passi_json: str) -> list[dict]:
    try:
        return json.loads(passi_json)
    except (json.JSONDecodeError, TypeError):
        return []


def _chi_puo(capaci: list[dict], tutti: list[dict]) -> str:
    """
    Chi può eseguire questo piano — **detto, non solo applicato**.

    Il selettore filtrato da solo lascerebbe chiedersi perché un dispositivo
    non compare. Una riga che lo dichiara costa niente e toglie la domanda.
    """
    if not capaci:
        return ('<span class="no">nessun dispositivo accoppiato ha tutte le '
                'capacità che servono</span>')
    nomi = ", ".join(e(d["name"] or d["device_id"]) for d in capaci)
    if len(capaci) == len(tutti):
        return f"eseguibile da tutti: {nomi}"
    return f"eseguibile da: {nomi}"


def _elenco_piani(piani: list[dict], dispositivi: list[dict],
                  bozza: dict[str, Any] | None = None) -> str:
    if not piani:
        return '<div class="riquadro vuoto">Nessun piano salvato.</div>'

    def riquadro(p: dict) -> str:
        # **Solo chi può.** Un piano con `goto_location` offerto a una
        # telecamera è un errore che il sistema scopriva da sé, ma alle tre di
        # notte: qui l'elenco contiene già soltanto i dispositivi il cui
        # manifest regge tutti i passi.
        capaci = compiti.esecutori(_passi_di(p["passi"]), dispositivi)
        opzioni = "".join(
            f'<option value="{e(d["device_id"])}">{e(d["name"] or d["device_id"])}</option>'
            for d in capaci
        )

        # «Esegui ora» non è solo una comodità per provare: per un dispositivo
        # senza voce, come una telecamera, è l'unico modo che una persona ha di
        # chiedergli qualcosa.
        adesso = (
            f'<form method="post" action="/programmazione/piani/{p["id"]}/esegui" '
            f'class="riga" style="display:inline-flex">'
            f'<select name="device_id" style="{SELETTORE}; padding:2px 6px; font-size:12px">'
            f'{opzioni}</select>'
            f'<button type="submit" class="minuto">Esegui ora</button></form>'
        ) if capaci else ""

        # Il modulo mostra la **bozza rifiutata** se il salvataggio di questo
        # piano è appena fallito, e il testo salvato in tutti gli altri casi:
        # una correzione respinta per un nome già preso non deve costare la
        # riscrittura dei passi.
        suo = bozza if bozza and bozza.get("id") == p["id"] else None
        modulo = _modulo_piano(
            f'/programmazione/piani/{p["id"]}/modifica',
            suo["nome"] if suo else p["nome"],
            suo["descrizione"] if suo else (p["descrizione"] or ""),
            suo["passi"] if suo else _passi_in_testo(p["passi"]),
            "Salva le modifiche",
            suo["errore"] if suo else None,
        )

        return (
            f'<div class="nota"><div class="testa"><h3>{e(p["nome"])}</h3>'
            f'<div style="display:flex; gap:8px; align-items:center">{adesso}'
            f'<form method="post" action="/programmazione/piani/{p["id"]}/elimina" '
            f'onsubmit="return confirm(\'Eliminare il piano e le sue programmazioni?\')">'
            f'<button type="submit" class="minuto">Elimina</button></form></div></div>'
            f'<p>{e(p["descrizione"] or "")}</p>'
            f'<p class="azione" style="margin-top:8px">{e(_passi_in_riga(p["passi"]))}</p>'
            f'<p class="q" style="margin-top:6px">{_chi_puo(capaci, dispositivi)}</p>'
            f'<details{" open" if suo else ""}><summary>Modifica</summary>'
            f'<div style="margin-top:12px">{modulo}</div></details></div>'
        )

    return "".join(riquadro(p) for p in piani)


def programmazione(
    piani: list[dict],
    compiti: list[dict],
    dispositivi: list[dict],
    errore: str | None = None,
    bozza: dict[str, Any] | None = None,
) -> str:
    """
    Piani e compiti nella stessa pagina, di proposito.

    Sono due tabelle nel database ma una cosa sola nella testa di chi la usa:
    «alle otto il robot mi ricorda le medicine». Separarle costringerebbe a
    tenere a mente un passaggio che non interessa a nessuno.

    La `bozza` è quello che qualcuno ha appena scritto e la piattaforma ha
    rifiutato. L'errore si mostra **accanto al modulo che l'ha causato**, non in
    cima alla pagina: con dieci piani salvati, un avviso in testa parla di
    qualcosa che sta tre schermate più giù.
    """
    nuovo = bozza if bozza and bozza.get("id") is None else None
    avviso = (f'<div class="riquadro"><span class="no">{e(errore)}</span></div>'
              if errore and not bozza else "")

    corpo = f"""
  <h1>Programmazione</h1>
  <p class="sub">Cosa il robot fa da solo, a un'ora stabilita, senza che nessuno chieda niente</p>
  {avviso}

  <h2>Compiti programmati</h2>
  {_tabella_compiti(compiti)}

  <h2>Programma un piano</h2>
  {_modulo_programmazione(piani, dispositivi)}

  <h2>Piani salvati</h2>
  {_elenco_piani(piani, dispositivi, bozza)}

  <h2>Scrivi un piano</h2>
  <div class="riquadro">
    <p style="margin-top:0" class="q">Un'azione per riga, con il suo argomento dopo i due punti.
      I nomi delle azioni sono quelli che il dispositivo dichiara nel manifest — li trovi
      nella sua scheda.</p>
    {_modulo_piano(
        "/programmazione/piani",
        nuovo["nome"] if nuovo else "",
        nuovo["descrizione"] if nuovo else "",
        nuovo["passi"] if nuovo else "",
        "Salva il piano",
        nuovo["errore"] if nuovo else None,
    )}
  </div>"""
    return layout("Programmazione", "/programmazione", corpo)


def _innesco_in_chiaro(r: dict) -> str:
    da = f"da {e(r['da_device'])}" if r["da_device"] else "da qualunque dispositivo"
    if r["tipo"] == "evento":
        return f'l\'evento <span class="etichetta">{e(r["evento"])}</span> {da}'
    return f"l'arrivo di un'immagine {da}"


def _fascia_in_chiaro(r: dict) -> str:
    if not r["ora_da"] or not r["ora_a"]:
        return "sempre"
    return f'fra le {e(r["ora_da"])} e le {e(r["ora_a"])}'


def regole(elenco: list[dict], piani: list[dict], dispositivi: list[dict],
           errore: str | None = None) -> str:
    """
    Le regole, una frase per riga.

    Il terzo oggetto del sistema: c'era il piano (cosa), c'era il compito
    (quando), mancava il **su cosa**. Sono indipendenti fra loro per scelta —
    chi vuole comportamenti articolati scrive più regole — perché un sistema che
    muove cose in casa di qualcuno deve poter essere letto una riga alla volta.
    """
    avviso = f'<div class="riquadro"><span class="no">{e(errore)}</span></div>' if errore else ""

    if elenco:
        righe = "".join(
            f"<tr>"
            f'<td><strong>{e(r["nome"])}</strong><br>'
            f'<span class="q">{"attiva" if r["attiva"] else "spenta"} · '
            f'pausa {e(r["pausa_minuti"])} min</span></td>'
            f'<td class="q">quando arriva {_innesco_in_chiaro(r)}<br>'
            f'{_fascia_in_chiaro(r)}</td>'
            f'<td><span class="azione">{e(r["piano_nome"])}</span><br>'
            f'<span class="q">su {e(r["su_device"])}</span></td>'
            f'<td class="q nowrap">{e(quando(r["ultimo_scatto"])) if r["ultimo_scatto"] else "mai"}</td>'
            f'<td class="nowrap">'
            f'<form method="post" action="/regole/{r["id"]}/commuta" style="display:inline">'
            f'<button type="submit" class="minuto">{"Spegni" if r["attiva"] else "Accendi"}</button></form> '
            f'<form method="post" action="/regole/{r["id"]}/elimina" style="display:inline" '
            f'onsubmit="return confirm(\'Eliminare questa regola?\')">'
            f'<button type="submit" class="minuto">Elimina</button></form></td>'
            f"</tr>"
            for r in elenco
        )
        tabella = ('<div class="riquadro"><table>'
                   '<tr><th>Regola</th><th>Quando</th><th>Fa</th><th>Ultimo scatto</th><th></th></tr>'
                   + righe + "</table></div>")
    else:
        tabella = ('<div class="riquadro vuoto">Nessuna regola. Il sistema fa solo quello '
                   'che gli si chiede a voce o quello che è programmato a un\'ora.</div>')

    if not piani or not dispositivi:
        modulo = ('<div class="riquadro"><p style="margin:0" class="q">'
                  'Servono almeno un piano e un dispositivo.</p></div>')
    else:
        opzioni_piani = _opzioni_piani(piani, dispositivi)
        opzioni_dispositivi = "".join(
            f'<option value="{e(d["device_id"])}">{e(d["name"] or d["device_id"])}</option>'
            for d in dispositivi
        )
        opzioni_da = ('<option value="">qualunque dispositivo</option>'
                      + opzioni_dispositivi)
        modulo = (
            '<div class="riquadro"><form method="post" action="/regole">'
            '<p><input name="nome" placeholder="Nome della regola"'
            ' style="width:100%; box-sizing:border-box" required></p>'
            f'<p class="q">Quando arriva <select name="tipo" style="{SELETTORE}">'
            '<option value="evento">un evento</option>'
            '<option value="immagine">un\'immagine</option></select>'
            f' chiamato <input name="evento" placeholder="person_detected" size="18">'
            f' &nbsp;da <select name="da_device" style="{SELETTORE}">{opzioni_da}</select></p>'
            f'<p class="q">Fra le <input name="ora_da" size="5" placeholder="23:00">'
            ' e le <input name="ora_a" size="5" placeholder="06:00">'
            ' &nbsp;(vuoto = sempre) &nbsp; pausa minima'
            ' <input name="pausa_minuti" value="10" size="4"> minuti</p>'
            f'<p class="q">Esegui <select name="plan_id" style="{SELETTORE}">{opzioni_piani}</select>'
            f' su <select name="su_device" style="{SELETTORE}">{opzioni_dispositivi}</select></p>'
            '<button type="submit">Crea la regola</button></form></div>'
        )

    corpo = f"""
  <h1>Regole</h1>
  <p class="sub">Cosa succede quando succede qualcosa, senza che nessuno chieda niente</p>
  {avviso}

  {tabella}

  <h2>Nuova regola</h2>
  {modulo}
  <p class="sub">Le regole sono <strong>indipendenti</strong>: quello che nasce da una regola
    non ne fa scattare un'altra. Senza questo divieto basterebbe «arriva un'immagine → scatta
    una foto» per riempire una casa di fotografie a ciclo continuo.</p>"""
    return layout("Regole", "/regole", corpo)


def attivita(interazioni: list[dict], totale: int,
             correnti: list[dict] | None = None) -> str:
    """
    Cosa è successo, e cosa sta succedendo adesso.

    **Si ricarica da sola**, ed è l'unica pagina che lo fa. Non per vezzo: qui
    c'è il pulsante che ferma un piano, e un piano `sempre:` comincia dopo che
    la pagina è stata aperta. Senza ricarica il riquadro «In corso adesso» non
    comparirebbe mai a chi era già qui, e per fermare un robot bisognerebbe
    ricordarsi di premere F5 — cioè proprio nel momento in cui si ha fretta.
    """
    corpo = f"""
  <h1>Attività</h1>
  <p class="sub">Cosa è stato detto al robot e cosa ha risposto — {totale} interazioni registrate</p>
  {_piani_in_corso(correnti or [])}
  <div class="riquadro">{_tabella_interazioni(interazioni, mostra_dispositivo=True)}</div>"""
    return layout("Attività", "/attivita", corpo, aggiorna_ogni=SECONDI_RICARICA_ATTIVITA)


#: Ogni quanto si ricarica la pagina Attività.
#:
#: Dieci secondi: abbastanza rado da poter leggere la tabella senza che sparisca
#: sotto gli occhi, abbastanza fitto da far comparire il pulsante «Ferma» prima
#: che il robot abbia fatto molta strada.
SECONDI_RICARICA_ATTIVITA = 10


def _piani_in_corso(correnti: list[dict]) -> str:
    """
    Cosa sta girando adesso, e il pulsante per fermarlo.

    **Compare solo quando c'è qualcosa.** Un riquadro vuoto in cima a ogni
    pagina è rumore; un riquadro che appare quando il robot sta facendo un giro
    è la cosa che si cerca con gli occhi entrando nella stanza.

    Il pulsante non è un accessorio: un piano `sempre:` si ricarica da sé e va
    avanti finché qualcuno non lo ferma. Senza questo, «qualcuno» sarebbe solo
    un riavvio della piattaforma.
    """
    if not correnti:
        return ""
    righe = "".join(
        f"""
      <tr>
        <td><strong>{e(p.get("descrizione") or "piano senza nome")}</strong>
            {' <span class="etichetta">si ripete</span>' if p.get("si_ripete") else ""}</td>
        <td class="sub">{e(p["session_id"].removeprefix("s-"))}</td>
        <td class="sub">da {p.get("da_secondi", 0)} s</td>
        <td>
          <form method="post" action="/attivita/ferma">
            <input type="hidden" name="session_id" value="{e(p["session_id"])}">
            <button class="pericolo">Ferma</button>
          </form>
        </td>
      </tr>"""
        for p in correnti
    )
    return f"""
  <div class="riquadro">
    <h2>In corso adesso</h2>
    <table><tbody>{righe}</tbody></table>
  </div>"""


#: Le viste sulla pagina degli eventi: chiave → etichetta.
#:
#: **Si parte da «quello che conta» e non da «tutto».** L'83 % del registro è
#: `posizione`, `person_detected` e `person_lost`: aprire la pagina su quelli
#: vuol dire che per trovare una caduta bisogna scorrere duecento righe di
#: robot che si sposta. Chi vuole il grezzo lo chiede, ed è un clic.
VISTE_EVENTI = (
    ("conta", "quello che conta"),
    ("cadute", "cadute"),
    ("tutto", "tutto"),
)


def eventi(elenco: list[dict], totale: int, dispositivi: list[dict],
           scelto: str | None = None, vista: str = "conta",
           totale_senza_filtro: int | None = None,
           nascosti: tuple[str, ...] = ()) -> str:
    """
    Tutti gli eventi, di tutti i dispositivi, in una pagina sola.

    Prima esistevano solo dentro la scheda di un dispositivo, quindici alla
    volta: per sapere se una telecamera aveva visto qualcuno bisognava già
    sospettare quale. Ma gli eventi sono **la metà proattiva del sistema** —
    la parte che parla per prima — e non avevano una porta d'ingresso, mentre
    ce l'avevano le cose che si ordinano.

    Servirà anche a decidere la zona di interesse del giardino: per sapere
    quanti passaggi sono di casa e quanti della strada bisogna poterli contare,
    non ricordarseli.
    """
    nomi = {d["device_id"]: (d["name"] or d["device_id"]) for d in dispositivi}

    def _link(indirizzo: str, etichetta: str, attiva: bool) -> str:
        stile = "border-bottom-color:var(--accento); color:var(--testo)" if attiva else ""
        return (f'<a href="{indirizzo}" class="etichetta" '
                f'style="border-bottom:2px solid transparent; {stile}">{e(etichetta)}</a>')

    def _con(**cambia: str | None) -> str:
        """L'indirizzo di questa pagina con un parametro cambiato e l'altro tenuto."""
        parametri = {"dispositivo": scelto, "vista": vista}
        parametri.update(cambia)
        coda = "&".join(f"{k}={v}" for k, v in parametri.items() if v)
        return f"/eventi?{coda}" if coda else "/eventi"

    # **Due filtri su due righe, non mescolati.** Uno sceglie *di chi*, l'altro
    # *che cosa*: messi in fila diventano una lista di dieci etichette in cui
    # non si capisce quali si escludano a vicenda.
    per_tipo = "".join(
        _link(_con(vista=chiave), etichetta, chiave == vista)
        for chiave, etichetta in VISTE_EVENTI
    )
    per_dispositivo = _link(_con(dispositivo=None), "tutti", scelto is None) + "".join(
        _link(_con(dispositivo=d["device_id"]), nomi[d["device_id"]],
              d["device_id"] == scelto)
        for d in dispositivi
    )
    filtri = (f'<div style="margin:0 0 6px">{per_tipo}</div>'
              f'<div>{per_dispositivo}</div>')

    qui = _con()

    def _nascondi(tipo: str) -> str:
        """La crocetta accanto a un tipo: toglie **il tipo**, non la riga."""
        return (f'<form method="post" action="/eventi/nascondi" style="display:inline">'
                f'<input type="hidden" name="tipo" value="{e(tipo)}">'
                f'<input type="hidden" name="torna" value="{e(qui)}">'
                f'<button type="submit" class="minuto" title="non mostrare più'
                f' «{e(tipo)}»">×</button></form>')

    if elenco:
        righe = "".join(
            f'<tr><td class="nowrap q">{e(quando(ev["at"]))}</td>'
            f'<td class="q nowrap">{e(nomi.get(ev["device_id"], ev["device_id"]))}</td>'
            f'<td class="nowrap"><span class="etichetta">{e(ev["tipo"])}</span>'
            f'{_nascondi(ev["tipo"])}</td>'
            f'<td class="azione">{e(ev["dati"] or "")}</td></tr>'
            for ev in elenco
        )
        tabella = ('<table><tr><th>Quando</th><th>Chi</th><th>Evento</th>'
                   f'<th>Dettagli</th></tr>{righe}</table>')
    else:
        tabella = '<span class="vuoto">Nessun evento segnalato.</span>'

    # **Quello che è nascosto si vede sempre.** Un filtro che non dichiara cosa
    # toglie è indistinguibile da un sistema che ha smesso di registrare — e la
    # prima volta che serve davvero quel registro, nessuno si ricorda di aver
    # spento qualcosa sei mesi prima.
    striscia = ""
    if nascosti:
        voci = "".join(
            f'<form method="post" action="/eventi/mostra" style="display:inline">'
            f'<input type="hidden" name="tipo" value="{e(t)}">'
            f'<input type="hidden" name="torna" value="{e(qui)}">'
            f'<button type="submit" class="minuto">{e(t)} ↩</button></form> '
            for t in nascosti
        )
        striscia = (
            f'<p class="sub" style="margin:0 0 10px">Tipi nascosti — restano nel'
            f' registro, non si vedono qui. Clicca per rimetterli: {voci}</p>'
        )

    quali = f" di {e(nomi.get(scelto, scelto))}" if scelto else ""
    # **Quanti se ne stanno nascondendo si dice.** Un filtro che mostra 140
    # righe senza aggiungere «su 836» fa credere che il registro sia quello, e
    # una notte senza cadute si legge uguale a una notte non registrata.
    nascosti = ""
    if totale_senza_filtro is not None and totale_senza_filtro > totale:
        nascosti = (f" — ne restano fuori {totale_senza_filtro - totale} su"
                    f" {totale_senza_filtro}, che questa vista non mostra")
    corpo = f"""
  <h1>Eventi</h1>
  <p class="sub">Quello che i dispositivi hanno notato da soli — {totale} eventi{quali}
     conservati{nascosti}</p>
  <div style="margin:0 0 14px">{filtri}</div>
  {striscia}
  <div class="riquadro">{tabella}</div>"""
    return layout("Eventi", "/eventi", corpo)


def _misura(byte: int | None) -> str:
    if not byte:
        return ""
    if byte < 1024 * 1024:
        return f"{byte // 1024} KB"
    return f"{byte / (1024 * 1024):.1f} MB"


def contenuti(elenco: list[dict], luoghi: list[str] | None = None,
              errore: str | None = None) -> str:
    """
    La libreria di quello che il robot può mettere in scena.

    **I nomi sono l'interfaccia.** Chi parla al robot dice «metti il video del
    compleanno», e un piano scritto a mano dice `play_media: Compleanno`: il
    nome è la sola cosa che attraversa tutto il sistema. L'indirizzo lo conosce
    solo la piattaforma, e cambiare dove sta un file non richiede di toccare né
    il robot né i piani.

    Caricare o collegare sono due moduli separati, non uno con un interruttore.
    Un modulo che cambia significato a seconda di una casella costringe a
    leggerlo due volte per capire cosa farà.
    """
    avviso = f'<div class="riquadro"><span class="no">{e(errore)}</span></div>' if errore else ""

    if elenco:
        righe = "".join(
            f'<tr><td><strong>{e(c["nome"])}</strong></td>'
            f'<td><span class="etichetta">{e(c["tipo"])}</span></td>'
            f'<td class="q">'
            + (f'<a href="{e(c["url"])}" style="text-decoration:underline">'
               f'{e(c["url"][:70])}</a>' if c["url"]
               else f'<a href="/contenuti/{c["id"]}/file" style="text-decoration:underline">'
                    f'caricato qui</a> · {e(_misura(c["bytes"]))}')
            + '</td>'
            f'<td class="q nowrap">'
            # Il continuo vince sulla durata, perché è l'informazione che
            # cambia come si comporta il robot. `.get` e non `[...]`: su un
            # database aggiornato da una versione vecchia la colonna c'è, ma
            # una riga costruita a mano in un test potrebbe non averla, e la
            # pagina non deve morire per questo.
            + ("∞ continuo" if c.get("continuo")
               else f'{e(c["secondi"])} s' if c["tipo"] == "immagine" else "—")
            + '</td>'
            f'<td class="q">{_luogo_in_chiaro(c.get("dove"), luoghi or [])}</td>'
            f'<td><form method="post" action="/contenuti/{c["id"]}/elimina" '
            f'onsubmit="return confirm(\'Eliminare «{e(c["nome"])}»?\')">'
            f'<button type="submit" class="minuto">Elimina</button></form></td></tr>'
            for c in elenco
        )
        tabella = ('<div class="riquadro"><table><tr><th>Nome</th><th>Tipo</th>'
                   '<th>Dove sta il file</th><th>In scena</th>'
                   '<th>Di quale posto</th><th></th></tr>'
                   + righe + '</table></div>')
    else:
        tabella = ('<div class="riquadro vuoto">Nessun contenuto. Finché la libreria '
                   'è vuota il robot non offre nemmeno di riprodurre qualcosa.</div>')

    tipi = "".join(f'<option value="{t}">{t}</option>' for t in ("video", "immagine", "audio"))

    corpo = f"""
  <h1>Contenuti</h1>
  <p class="sub">Video, immagini e musica che il robot può mettere in scena — si chiamano
     per nome</p>
  {avviso}

  <h2>In libreria</h2>
  {tabella}

  <h2>Carica un file</h2>
  <div class="riquadro">
    <p style="margin-top:0" class="q">Il file resta sulla piattaforma e il robot se lo
      prende da qui, con la sua chiave. Non esce di casa.</p>
    <form method="post" action="/contenuti/carica" enctype="multipart/form-data">
      <p style="{RIGA_MODULO}"><input name="nome" placeholder="Come si chiama"
         style="width:100%" required></p>
      <p style="{RIGA_MODULO}" class="q">
        Tipo <select name="tipo" style="{SELETTORE}">{tipi}</select>
        &nbsp; in scena per <input name="secondi" value="20" size="4"> secondi
        <em>(solo le immagini)</em>
        &nbsp; di: {_selettore_luogo("dove", luoghi or [], vuoto="nessun posto in particolare")}</p>
      <p style="{RIGA_MODULO}"><input type="file" name="file" required></p>
      <button type="submit">Carica</button>
    </form>
  </div>

  <h2>Collega un indirizzo</h2>
  <div class="riquadro">
    <p style="margin-top:0" class="q">Un file che sta già da qualche parte — un NAS di casa,
      un web server — oppure <strong>una radio su internet</strong>. Dev'essere il
      collegamento al flusso vero (mp4, jpg, mp3, m3u8), non a una pagina che lo contiene.</p>
    <form method="post" action="/contenuti/collega">
      <p style="{RIGA_MODULO}"><input name="nome" placeholder="Come si chiama"
         style="width:100%" required></p>
      <p style="{RIGA_MODULO}"><input name="url" placeholder="http://192.168.1.9/video/mare.mp4"
         style="width:100%" required></p>
      <p style="{RIGA_MODULO}" class="q">
        Tipo <select name="tipo" style="{SELETTORE}">{tipi}</select>
        &nbsp; in scena per <input name="secondi" value="20" size="4"> secondi
        <em>(solo le immagini)</em>
        &nbsp; di: {_selettore_luogo("dove", luoghi or [], vuoto="nessun posto in particolare")}</p>
      <p style="{RIGA_MODULO}" class="q">
        <label><input type="checkbox" name="continuo" value="1"> <strong>Flusso continuo</strong>
          — una radio, una webcam: non finisce da solo</label><br>
        <em>Spuntalo e il robot smette di aspettare la fine: parte, e resta acceso finché
        non gli dici di smettere. Senza, dopo otto minuti lo spegnerebbe credendo che si
        sia bloccato.</em></p>
      <button type="submit">Collega</button>
    </form>
  </div>"""
    return layout("Contenuti", "/contenuti", corpo)


def accoppiamento(codice: str, scadenza: str) -> str:
    corpo = f"""
  <h1>Accoppiamento</h1>
  <p class="sub">Aggiungere un agente fisico alla piattaforma</p>

  <div class="riquadro">
    <div class="codice">{e(codice)}</div>
    <p class="sub" style="margin:12px 0 0">Valido fino al {e(quando(scadenza))}.</p>
  </div>

  <h2>Sul robot temi</h2>
  <div class="riquadro">
    <ol style="margin:0;padding-left:22px;line-height:2">
      <li>Tocco prolungato sulla striscia in alto</li>
      <li>Inserisci il PIN (al primo accesso lo scegli)</li>
      <li>Controlla l'indirizzo della piattaforma</li>
      <li>Digita il codice qui sopra e premi <strong>Accoppia</strong></li>
    </ol>
    <p class="sub" style="margin-bottom:0">Il codice serve una volta sola nella vita del
      dispositivo: dopo vale la API key, che non scade.</p>
  </div>

  <h2>Emettere un codice nuovo</h2>
  <div class="riquadro">
    <p style="margin-top:0">Chi si fosse annotato quello attuale non potrà più usarlo.</p>
    <form method="post" action="/accoppiamento/nuovo">
      <button type="submit">Emetti un codice nuovo</button>
    </form>
  </div>"""
    return layout("Accoppiamento", "/accoppiamento", corpo)


def _scelta_dei_tipi(noti: list[str] | None, scelti: tuple[str, ...]) -> str:
    """
    Quali eventi entrano nel riassunto.

    **È una scelta editoriale, non tecnica**, e per questo sta qui e non in una
    costante nel codice: risponde a «che cosa avrei voluto sapere?», e la
    risposta cambia da una casa a un'esposizione. In sette giorni il registro di
    prova ha raccolto trecento cambi di stanza del robot: tutti veri, nessuno
    utile a chi si sveglia.

    L'elenco comprende anche i tipi **mai accaduti**, presi dai manifest: chi
    configura deve poter chiedere di essere avvisato di una caduta prima che ne
    succeda una.
    """
    if not noti:
        return ""
    caselle = "".join(
        f'<p style="{RIGA_MODULO}"><label>'
        f'<input type="checkbox" name="tipi" value="{e(t)}"'
        f'{" checked" if t in scelti else ""}> <code>{e(t)}</code>'
        f'{f" — {e(cronaca.IN_ITALIANO[t])}" if t in cronaca.IN_ITALIANO else ""}'
        f'</label></p>'
        for t in noti
    )
    return f"""
  <h2>Che cosa entra nel riassunto</h2>
  <div class="riquadro">
    <p style="margin-top:0" class="q">Il riassunto della notte — quello che si chiede a voce
      o che arriva per email — elenca solo questi. Gli altri restano nel registro e vengono
      contati in fondo, così si sa che sono stati tolti.</p>
    <form method="post" action="/impostazioni/cronaca">
      {caselle}
      <button type="submit">Applica</button>
    </form>
  </div>
"""


def impostazioni(
    errore: str | None,
    versione: str,
    modello: str,
    endpoint_llm: str,
    posta: dict,
    capacita_piattaforma: list[dict],
    server_mcp: list[dict],
    ambito: str = "globale",
    tipi_noti: list[str] | None = None,
    tipi_scelti: tuple[str, ...] = (),
) -> str:
    avviso = ('<p style="color:#E08040">La password deve avere almeno 8 caratteri '
              'e le due copie devono coincidere.</p>') if errore else ""

    pronta = posta.get("pronta")
    stato_posta = (
        f'<span class="si">●</span> Pronta — {e(posta.get("inviate_oggi", 0))} '
        f'messaggi inviati oggi'
        if pronta else
        f'<span class="no">●</span> Non configurata: {e(posta.get("motivo", ""))}'
    )
    if server_mcp:
        sezione_mcp = "".join(
            f'<p style="margin:0 0 4px"><strong>{e(s["nome"])}</strong> '
            f'<span class="q">· {e(s["come_si_dice"])} '
            f'· {e(s["comando"])}</span></p>'
            + "".join(
                f'<p style="margin:0 0 2px 16px"><span class="etichetta">{e(t["nome"])}</span> '
                f'<span class="q">{e(t["descrizione"])[:80]}</span></p>'
                for t in s["strumenti"]
            )
            + '<p style="margin:8px 0 14px"></p>'
            for s in server_mcp
        ) + (
            '<p class="sub" style="margin-bottom:0">Tre gradini. Gli strumenti di '
            '<strong>sola lettura</strong> sono a disposizione del modello e rispondono a '
            'voce. Quelli che <strong>scrivono in casa</strong> pure, ma solo perché il loro '
            'effetto resta dentro DomusMind, si disfa dicendo il contrario e si vede — la '
            'lista della spesa. Quelli che <strong>scrivono fuori</strong> no: si usano '
            'dentro un piano, come le capacità della piattaforma.</p>'
        )
    else:
        sezione_mcp = (
            '<span class="vuoto">Nessun server collegato.</span>'
            '<p class="sub" style="margin-bottom:0">Si configurano in '
            '<code>platform/mcp.json</code> — c\'è un esempio in '
            '<code>mcp.json.esempio</code>. La piattaforma li avvia da sé; '
            'uno che non parte non le impedisce di partire.</p>'
        )

    righe_capacita = "".join(
        f'<tr><td><span class="etichetta">{e(c["name"])}</span></td>'
        f'<td class="q">{e(c["description"])}</td></tr>'
        for c in capacita_piattaforma
    )
    corpo = f"""
  <h1>Impostazioni</h1>
  <p class="sub">Account e stato della piattaforma</p>

  <h2>Password dell'amministratore</h2>
  <div class="riquadro">{avviso}
    <form method="post" action="/impostazioni/password" class="riga">
      <input name="password" type="password" placeholder="Nuova password">
      <input name="conferma" type="password" placeholder="Conferma">
      <button type="submit">Cambia</button>
    </form>
    <p class="sub" style="margin-bottom:0">Quella generata al primo avvio è stata stampata
      nel registro del server: conviene cambiarla.</p>
  </div>

  <h2>Ambito della conoscenza</h2>
  <div class="riquadro">
    <p style="margin-top:0" class="q">Fin dove arriva una nota — o un contenuto — legata a
      un luogo. Le note senza luogo valgono sempre, in tutti e due i casi.</p>
    <form method="post" action="/impostazioni/ambito">
      <p style="{RIGA_MODULO}"><label>
        <input type="radio" name="ambito" value="globale"{' checked' if ambito == 'globale' else ''}>
        <strong>globale</strong> — vale anche altrove, messa davanti quando sei lì.
        <span class="q">Una casa: «dove sono le medicine?» funziona da ogni stanza.</span>
      </label></p>
      <p style="{RIGA_MODULO}"><label>
        <input type="radio" name="ambito" value="locale"{' checked' if ambito == 'locale' else ''}>
        <strong>locale</strong> — vale <em>solo lì</em>, altrove il robot dice di non averla.
        <span class="q">Un'esposizione: davanti a un'auto non deve avere le schede delle
        altre undici.</span>
      </label></p>
      <button type="submit">Applica</button>
    </form>
    <p class="sub" style="margin-bottom:0">Si cambia anche da dentro un piano, con
      <code>imposta_ambito: locale</code> — e resta così finché non lo si rimette,
      come il rilevamento di presenza. Quando è locale c'è un segno in testa a ogni pagina.</p>
  </div>

  {_scelta_dei_tipi(tipi_noti, tipi_scelti)}

  <h2>Piattaforma</h2>
  <div class="riquadro"><table>
    <tr><td class="q">Versione</td><td>{e(versione)}</td></tr>
    <tr><td class="q">Modello</td><td>{e(modello)}</td></tr>
    <tr><td class="q">Endpoint LLM</td><td>{e(endpoint_llm)}</td></tr>
  </table></div>

  <h2>Cosa sa fare la piattaforma</h2>
  <div class="riquadro">
    <p style="margin-top:0" class="q">Capacità che non appartengono a nessun dispositivo e
      che si possono usare dentro un piano, mescolate a quelle del robot o della telecamera.
      <strong>Non sono a disposizione della voce</strong>: un piano lo scrive una persona.</p>
    <table>
      <tr><th>Capacità</th><th>Descrizione</th></tr>
      {righe_capacita}
    </table>
  </div>

  <h2>Strumenti esterni (MCP)</h2>
  <div class="riquadro">{sezione_mcp}</div>

  <h2>Posta</h2>
  <div class="riquadro">
    <p style="margin-top:0">{stato_posta}</p>
    <form method="post" action="/impostazioni/posta">
      <p class="q">Server <input name="smtp_server" value="{e(posta.get('smtp_server') or '')}"
         placeholder="smtp.esempio.it" size="24">
        &nbsp; porta <input name="smtp_porta" value="{e(posta.get('smtp_porta') or '587')}" size="5"></p>
      <p class="q">Mittente <strong>{e(posta.get('mittente') or '(non configurato)')}</strong>
        — arriva dal file <code>.env</code>, non da qui</p>
      <p class="q">Destinatari, separati da virgola
        <input name="smtp_destinatari" value="{e(posta.get('smtp_destinatari') or '')}"
         style="width:100%; box-sizing:border-box"></p>
      <button type="submit">Salva</button>
    </form>
    <p class="sub" style="margin-bottom:0">Indirizzo e <strong>password per app</strong> si
      leggono dal file <code>.env</code> — <code>GMAIL_ADDRESS</code> e
      <code>GMAIL_APP_PASSWORD</code> — e non vengono scritti da nessuna parte. Qui resta
      solo <em>a chi</em> mandare: quello si cambia spesso e non è un segreto.</p>
  </div>

  <h2>Sessione</h2>
  <div class="riquadro">
    <form method="post" action="/logout"><button type="submit">Esci</button></form>
  </div>"""
    return layout("Impostazioni", "/impostazioni", corpo)


# ── pezzi riusati ──────────────────────────────────────────────────────────

def _capacita_in_breve(d: dict) -> str:
    if not d["manifest"]:
        return '<span class="no">nessun manifest</span>'
    capacita = json.loads(d["manifest"])["capabilities"]
    return "".join(f'<span class="etichetta">{e(c["name"])}</span>' for c in capacita)


def _dettaglio_manifest(manifest: dict) -> str:
    capacita = manifest.get("capabilities", [])
    contesto = manifest.get("context", {})
    alias = contesto.get("aliases", {})

    righe_capacita = "".join(
        f"""<tr>
          <td><strong class="q">{e(c['name'])}</strong></td>
          <td><span class="etichetta {'movimento' if c.get('category') == 'movement' else ''}">
                {e(c.get('category', '—'))}</span></td>
          <td>{e(c.get('description', ''))}</td>
          <td class="q">{e(', '.join(c.get('parameters', {}).get('properties', {}).keys()) or '—')}</td>
        </tr>"""
        for c in capacita
    ) or '<tr><td colspan="4" class="vuoto">Nessuna capacità dichiarata.</td></tr>'

    def location(nome: str) -> str:
        sinonimi = alias.get(nome, [])
        coda = f' <span class="q">({e(", ".join(sinonimi))})</span>' if sinonimi else ""
        return f'<span class="etichetta">{e(nome)}</span>{coda}'

    posizioni = " ".join(location(l) for l in contesto.get("locations", [])) or \
        '<span class="vuoto">Nessuna posizione sulla mappa.</span>'

    def elenco(chiave: str, etichetta: str) -> str:
        valori = manifest.get(chiave) or []
        dentro = "".join(f'<span class="etichetta">{e(v)}</span>' for v in valori) or \
            '<span class="vuoto">dichiarato ma vuoto — arriva in fase 2</span>'
        return f'<p style="margin:0 0 10px"><span class="q">{etichetta}</span><br>{dentro}</p>'

    return f"""
  <h2>Cosa sa fare</h2>
  <div class="riquadro"><table>
    <tr><th>Capacità</th><th>Categoria</th><th>Descrizione</th><th>Parametri</th></tr>
    {righe_capacita}
  </table></div>

  <h2>Cosa conosce</h2>
  <div class="riquadro">
    <p style="margin:0 0 10px"><span class="q">Posizioni sulla mappa</span><br>{posizioni}</p>
    {elenco('state', 'Stato riportabile')}
    {elenco('events', 'Eventi segnalabili')}
    <details><summary>Manifest completo</summary>
      <pre>{e(json.dumps(manifest, indent=2, ensure_ascii=False))}</pre>
    </details>
  </div>"""


def _tabella_interazioni(interazioni: list[dict], mostra_dispositivo: bool) -> str:
    if not interazioni:
        return '<p class="vuoto" style="margin:0">Nessuna interazione registrata.</p>'

    colonna_dispositivo = "<th>Dispositivo</th>" if mostra_dispositivo else ""

    def riga(i: dict) -> str:
        detto = e((i["say"] or "")[:150])
        if i["action"]:
            detto += f' <span class="azione">→ {e(i["action"])}</span>'
        if i["scartata"]:
            detto += f' <span class="no">(scartata: {e(i["scartata"])})</span>'
        cella_dispositivo = (
            f'<td class="q nowrap"><a href="/dispositivi/{e(i["device_id"])}">'
            f'{e(i["device_id"])}</a></td>' if mostra_dispositivo else ""
        )
        risposta = detto or '<span class="vuoto">—</span>'
        return (f'<tr><td class="q nowrap">{e(quando(i["at"]))}</td>{cella_dispositivo}'
                f'<td>{e(i["utterance"] or "—")}</td>'
                f'<td>{risposta}</td></tr>')

    return (f'<table><tr><th class="nowrap">Quando</th>{colonna_dispositivo}'
            f'<th style="width:30%">Detto al robot</th><th>Risposta</th></tr>'
            + "".join(riga(i) for i in interazioni) + "</table>")


def _png_incorporato(mappa: dict) -> str:
    """
    Il PNG dentro la pagina, non come seconda richiesta.

    Un `<image href="/mappa/....png">` dentro un SVG fa una richiesta a parte, e
    quella richiesta finiva sul login: l'immagine non si vedeva e la pagina non
    dava nessun errore — il modo peggiore di rompersi. Incorporarla toglie di
    mezzo sia il cookie sia le differenze di browser su `href` e `xlink:href`.

    Si può perché è piccola: una griglia di 74.000 celle con quattro soli valori
    si comprime a circa 3 KB. Se un giorno fosse un edificio intero, questa
    scelta andrà rifatta — e allora il problema del cookie va risolto, non
    aggirato.
    """
    import base64 as _b64
    return _b64.b64encode(pianta.immagine(mappa)).decode()


def mappe(elenco: list[dict]) -> str:
    """
    Le mappe ricevute dai dispositivi, come immagine con i punti sopra.

    **Serve a verificare, non a lavorarci.** La mappa di reparto di O.C.I.O. è
    un'altra cosa, con le stanze dichiarate sopra lo sfondo. Qui si guarda il
    dato grezzo per sapere due cose: che la griglia sia arrivata intera, e che i
    punti con nome cadano dove devono.

    Il secondo controllo è l'unico modo di sapere se il verso dell'asse Y è
    quello giusto — un ribaltamento sbagliato produce una pianta plausibile con
    i punti specchiati, che è il genere di errore che non si vede finché
    qualcuno non va a cercare la base di ricarica dall'altra parte della stanza.
    """
    if not elenco:
        return layout("Mappe", "/mappa", """
<h1>Mappe</h1>
<p class="nota">Nessun dispositivo ha ancora mandato una mappa.</p>
<p class="nota">Si chiede con la capacità <code>manda_mappa</code> — a voce, o
da un piano. Arriva una volta: la pianta di un edificio non cambia abbastanza
da mandarla a ogni battito.</p>""")

    pezzi = []
    for m in elenco:
        larghezza, altezza = int(m["larghezza"]), int(m["altezza"])
        risoluzione = float(m["risoluzione"])
        punti = m.get("punti") or []

        # I muri virtuali per primi: stanno **sotto** i punti con nome, perché
        # sono il contesto e non il contenuto.
        segni = []
        for muro in (m.get("muri") or []):
            coord = " ".join(
                "{:.1f},{:.1f}".format(*pianta.in_pixel(m, float(v["x"]), float(v["y"])))
                for v in muro
            )
            segni.append(
                f'<polyline points="{coord}" fill="none" stroke="#E04040" '
                f'stroke-width="2" stroke-dasharray="4 3"/>'
            )
        for p in punti:
            cx, cy = pianta.in_pixel(m, float(p["x"]), float(p["y"]))
            segni.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="#40E0D0"/>'
                f'<text x="{cx + 7:.1f}" y="{cy + 4:.1f}" font-size="11" '
                f'fill="#40E0D0">{e(str(p["nome"]))}</text>'
            )
        fuori = [p for p in punti
                 if not (0 <= pianta.in_pixel(m, float(p["x"]), float(p["y"]))[0] <= larghezza
                         and 0 <= pianta.in_pixel(m, float(p["x"]), float(p["y"]))[1] <= altezza)]
        avviso = (f'<p class="nota" style="color:#E08040">⚠️ {len(fuori)} punti cadono '
                  f'fuori dall\'immagine: il verso dell\'asse Y o l\'origine non tornano.</p>'
                  if fuori else "")

        pezzi.append(f"""
<h2>{e(m["device_id"])}</h2>
<p class="nota">
  {larghezza}&times;{altezza} celle a {risoluzione} m &rarr;
  <strong>{larghezza * risoluzione:.1f} &times; {altezza * risoluzione:.1f} metri</strong>
  &middot; origine {m["origine_x"]}, {m["origine_y"]}
  &middot; {len(punti)} punti con nome
  &middot; {len(m.get("muri") or [])} muri virtuali
  &middot; {int(m["byte"]) // 1024} KB
  &middot; ricevuta {e(str(m.get("ricevuta", ""))[:19])}
</p>
{avviso}
<div style="position:relative;display:inline-block;background:#111;padding:8px">
  <svg viewBox="0 0 {larghezza} {altezza}" width="{min(larghezza * 2, 900)}"
       height="{min(larghezza * 2, 900) * altezza // larghezza}"
       xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
       style="display:block;image-rendering:pixelated">
    <image xlink:href="data:image/png;base64,{_png_incorporato(m)}" x="0" y="0"
           width="{larghezza}" height="{altezza}"/>
    {"".join(segni)}
  </svg>
</div>
<p class="nota">Grigio: non esplorato. Bianco: libero. Scuro: ostacolo.
Rosso tratteggiato: muri virtuali, cio&egrave; confini disegnati a mano che il
robot non attraversa &mdash; spiegano perch&eacute; non va da qualche parte.
Dei {larghezza * altezza} punti della griglia, la parte scura &egrave; quella
davvero misurata &mdash; il resto del contorno &egrave; il limite
dell'esplorazione, non un muro.</p>""")

    return layout("Mappe", "/mappa", "<h1>Mappe</h1>" + "".join(pezzi))


# ── il lettore di YouTube ──────────────────────────────────────────────────

def lettore_youtube(id_video: str) -> str:
    """
    La pagina che il robot apre in una WebView per riprodurre un video YouTube.

    **Perché una pagina servita dalla piattaforma e non un file dentro l'APK.**
    Due ragioni, e la seconda è quella che conta.

    La prima: cambiare il lettore non deve voler dire ricompilare e
    reinstallare il robot. Vale per i contenuti, vale qui.

    La seconda è tecnica e l'ho pagata provando. La IFrame API di YouTube
    controlla **l'origine** da cui viene incorporata. Una pagina caricata da
    `file:///android_asset/` ha origine `null`, e il lettore la rifiuta;
    caricare l'indirizzo `/embed/` nudo nella barra del browser — che è quello
    che avevo fatto la prima volta — dà **errore 153**, che sembra un guasto
    del dispositivo e invece è una prova fatta male. Servita da qui, l'origine
    è `http://<piattaforma>:8000` ed è un'origine vera, che YouTube accetta.

    La pagina non contiene niente di segreto — un identificativo di un video
    pubblico — ma resta dietro l'autenticazione del dispositivo come tutto il
    resto: una porta aperta «tanto non c'è niente dentro» è un'eccezione che
    poi qualcuno estende.
    """
    sicuro = "".join(c for c in id_video if c.isalnum() or c in "-_")[:11]
    return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Video</title>
<style>
  html,body {{ margin:0; height:100%; background:#000; overflow:hidden; }}
  #player, iframe {{ width:100%; height:100%; border:0; display:block; }}
</style>
</head>
<body>
<div id="player"></div>
<script>
  // Il robot ascolta questi messaggi: sono il modo in cui una pagina dice al
  // programma che la ospita «il video è finito». Senza, il passo di piano che
  // ha chiesto il video resterebbe appeso fino alla guardia dei trenta minuti.
  function avvisa(cosa) {{
    if (window.Robot && window.Robot.evento) window.Robot.evento(cosa);
  }}
  var player;
  window.onYouTubeIframeAPIReady = function () {{
    player = new YT.Player('player', {{
      videoId: '{sicuro}',
      playerVars: {{
        playsinline: 1, rel: 0, modestbranding: 1, autoplay: 1,
        origin: window.location.origin
      }},
      events: {{
        onReady: function (e) {{ e.target.playVideo(); }},
        onStateChange: function (e) {{ if (e.data === YT.PlayerState.ENDED) avvisa('finito'); }},
        onError: function (e) {{ avvisa('errore:' + e.data); }}
      }}
    }});
  }};
  // Se l'API non arriva entro quindici secondi non arriverà più: meglio dirlo
  // che lasciare uno schermo nero e un passo appeso.
  setTimeout(function () {{ if (!player) avvisa('errore:api'); }}, 15000);
</script>
<script src="https://www.youtube.com/iframe_api"></script>
</body>
</html>"""
