/*
 * Fotografa le pagine scritte da `rendi_pagine.py`.
 *
 * Sorella di `cattura.js`, che fa il login vero sul sito in esecuzione. Questa
 * apre l'HTML già reso su disco: **niente password**, e le schermate si possono
 * rifare ogni volta che il documento cambia, invece di quando qualcuno ritrova
 * la password dell'amministratore.
 *
 * Le immagini sono le stesse: stesso HTML, stesso foglio di stile, stessi dati.
 * Cambia solo la strada per arrivarci.
 *
 *     python3 tools/presentazione/rendi_pagine.py    # scrive le pagine
 *     node tools/presentazione/cattura_locale.js <cartella>
 *
 * `deviceScaleFactor: 2` perché il documento va anche stampato: a scala 1 le
 * schermate su carta sono sfocate.
 */
const path = require('path');
const fs = require('fs');
const { chromium } = require('/usr/local/lib/node_modules/@playwright/test');

const DENTRO = path.join(path.dirname(__filename), 'immagini');
const SORGENTE = process.argv[2];

if (!SORGENTE || !fs.existsSync(SORGENTE)) {
  console.error('Serve la cartella scritta da rendi_pagine.py');
  process.exit(1);
}

// Le altezze non sono arbitrarie: ogni pagina si taglia dove finisce la cosa
// che deve mostrare, così l'immagine nel documento non porta con sé mezza
// tabella vuota.
//
// `da` porta in vista un titolo prima di scattare: la pagina della
// programmazione comincia con i compiti, ma la cosa da far vedere sono i piani,
// che stanno più giù. Fotografare dall'alto avrebbe dato l'immagine di
// un'agenda invece che di una procedura.
const PAGINE = [
  { nome: 'piattaforma-panoramica', file: 'panoramica.html', h: 430 },
  { nome: 'piattaforma-regole', file: 'regole.html', h: 512 },
  {
    nome: 'piattaforma-programmazione',
    file: 'programmazione.html',
    h: 560,
    // Il piano più interessante, non il primo dell'elenco: quello che aspetta
    // una persona, le fa una domanda e si ripete.
    da: 'Visita della casa',
  },
  { nome: 'piattaforma-conoscenza', file: 'conoscenza.html', h: 480 },
];

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  const contesto = await browser.newContext({
    viewport: { width: 1040, height: 900 },
    deviceScaleFactor: 2,
  });
  const pagina = await contesto.newPage();

  for (const { nome, file, h, da } of PAGINE) {
    const url = 'file://' + path.join(SORGENTE, file);
    await pagina.goto(url);
    await pagina.waitForLoadState('networkidle');
    await pagina.setViewportSize({ width: 1040, height: h });
    if (da) {
      // Il titolo va in cima allo schermo, non appena dentro: quello che conta
      // è ciò che sta sotto.
      await pagina.evaluate((testo) => {
        const titolo = [...document.querySelectorAll('h2, h3, strong')]
          .find((n) => n.textContent.trim() === testo);
        if (titolo) window.scrollTo(0, titolo.getBoundingClientRect().top + window.scrollY - 40);
      }, da);
      await pagina.waitForTimeout(150);
    }
    const uscita = path.join(DENTRO, `${nome}.png`);
    await pagina.screenshot({ path: uscita });
    console.log('  ' + uscita);
  }

  await browser.close();
  console.log('catturate in', DENTRO);
})();
