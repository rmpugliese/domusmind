/*
 * Rifà le due schermate della piattaforma che finiscono nella presentazione.
 *
 * Vanno rifatte ogni volta che l'interfaccia cambia nome o aspetto: la prima
 * versione del documento è uscita con «RoboBrain» ancora scritto dentro le
 * immagini, che è il modo più facile di rinominare un sistema a metà.
 *
 * La password dell'amministratore arriva da fuori e non viene mai scritta qui
 * dentro:
 *
 *     PASSWORD_ADMIN='...' node tools/presentazione/cattura.js
 *
 * `deviceScaleFactor: 2` perché il documento va anche stampato: a scala 1 le
 * schermate su carta sono sfocate.
 */
const path = require('path');
const { chromium } = require('/usr/local/lib/node_modules/@playwright/test');

const DENTRO = path.join(path.dirname(__filename), 'immagini');
const PASSWORD = process.env.PASSWORD_ADMIN || process.argv[2];

if (!PASSWORD) {
  console.error('Serve la password: PASSWORD_ADMIN=... node tools/presentazione/cattura.js');
  process.exit(1);
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  const pagina = await browser.newContext({
    viewport: { width: 1040, height: 900 },
    deviceScaleFactor: 2,
  }).then((c) => c.newPage());

  await pagina.goto('http://127.0.0.1:8000/');
  await pagina.fill('input[name=username]', 'admin');
  await pagina.fill('input[name=password]', PASSWORD);
  await pagina.click('button[type=submit]');
  await pagina.waitForLoadState('networkidle');

  await pagina.setViewportSize({ width: 1040, height: 430 });
  await pagina.screenshot({ path: path.join(DENTRO, 'piattaforma-panoramica.png') });

  await pagina.goto('http://127.0.0.1:8000/regole');
  await pagina.waitForLoadState('networkidle');
  await pagina.setViewportSize({ width: 1040, height: 512 });
  await pagina.screenshot({ path: path.join(DENTRO, 'piattaforma-regole.png') });

  await browser.close();
  console.log('catturate in', DENTRO);
})();
