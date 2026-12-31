const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType, ImageRun,
  Table, TableRow, TableCell, WidthType, ShadingType, BorderStyle,
  PageBreak, LevelFormat, convertInchesToTwip,
} = require('docx');
const fs = require('fs');

const BLU = '1F3864';
const GRIGIO = '595959';
const CHIARO = 'F2F5F9';

const p = (text, opts = {}) => new Paragraph({
  spacing: { after: opts.after ?? 140, line: 300 },
  alignment: opts.align,
  indent: opts.indent,
  children: [new TextRun({ text, size: opts.size ?? 21, color: opts.color, italics: opts.italics, bold: opts.bold })],
});

// Paragrafo con parti in grassetto: le si passa come array di [testo, grassetto]
const pMix = (parti, opts = {}) => new Paragraph({
  spacing: { after: opts.after ?? 140, line: 300 },
  children: parti.map(([t, b]) => new TextRun({ text: t, bold: !!b, size: 21 })),
});

const h1 = (text) => new Paragraph({
  heading: HeadingLevel.HEADING_1,
  spacing: { before: 320, after: 160 },
  children: [new TextRun({ text, bold: true, size: 30, color: BLU })],
});

const h2 = (text) => new Paragraph({
  heading: HeadingLevel.HEADING_2,
  spacing: { before: 240, after: 120 },
  children: [new TextRun({ text, bold: true, size: 24, color: BLU })],
});

const citazione = (text) => new Paragraph({
  spacing: { before: 160, after: 200, line: 300 },
  indent: { left: convertInchesToTwip(0.3) },
  border: { left: { style: BorderStyle.SINGLE, size: 12, color: BLU, space: 12 } },
  children: [new TextRun({ text, size: 21, italics: true, color: GRIGIO })],
});

// Un piano, riga per riga. **Un paragrafo per riga, non un `\n`**: in un
// documento Word un a capo dentro un run non va a capo, e la prima versione di
// questo blocco è finita schiacciata su due righe di seguito — perdendo
// l'indentazione, che è precisamente la cosa che l'esempio doveva mostrare.
//
// I rientri sono spazi unificatori: uno spazio normale a inizio riga Word lo
// mangia, e i rami tornerebbero tutti allineati a sinistra.
const piano = (righe) => righe.map((riga, i) => new Paragraph({
  spacing: {
    before: i === 0 ? 160 : 0,
    after: i === righe.length - 1 ? 200 : 0,
    line: 260,
  },
  indent: { left: convertInchesToTwip(0.3) },
  border: { left: { style: BorderStyle.SINGLE, size: 12, color: BLU, space: 12 } },
  children: [new TextRun({
    text: riga.replace(/^ +/, (spazi) => ' '.repeat(spazi.length * 2)),
    size: 19,
    font: 'Consolas',
    color: GRIGIO,
  })],
}));

const LARGHEZZE = [3000, 6360];
const cella = (text, { bold, sfondo, width } = {}) => new TableCell({
  width: { size: width, type: WidthType.DXA },
  shading: sfondo ? { type: ShadingType.CLEAR, fill: sfondo, color: 'auto' } : undefined,
  margins: { top: 80, bottom: 80, left: 120, right: 120 },
  children: [new Paragraph({
    spacing: { after: 0, line: 280 },
    children: [new TextRun({ text, bold: !!bold, size: 20 })],
  })],
});

const tabella = (righe, larghezze = LARGHEZZE, intestazione = true) => new Table({
  columnWidths: larghezze,
  width: { size: larghezze.reduce((a, b) => a + b, 0), type: WidthType.DXA },
  rows: righe.map((riga, i) => new TableRow({
    tableHeader: intestazione && i === 0,
    children: riga.map((testo, j) => cella(testo, {
      bold: intestazione && i === 0,
      sfondo: intestazione && i === 0 ? CHIARO : undefined,
      width: larghezze[j],
    })),
  })),
});

const punti = (voci) => voci.map((v) => new Paragraph({
  numbering: { reference: 'elenco', level: 0 },
  spacing: { after: 90, line: 300 },
  children: Array.isArray(v)
    ? v.map(([t, b]) => new TextRun({ text: t, bold: !!b, size: 21 }))
    : [new TextRun({ text: v, size: 21 })],
}));

// Le immagini sono tutte prodotte qui: schermate dei nostri dispositivi e un
// disegno fatto a mano. Nessuna fotografia di prodotto presa da internet — sono
// materiale protetto, e in un documento che circola non è un dettaglio.
// I percorsi sono relativi a **questo file**, non alla cartella da cui si
// lancia: il documento va rigenerato ogni volta che il sistema cambia nome o
// aspetto, e uno script che funziona solo da una directory precisa è uno
// script che la seconda volta non parte.
const QUI = require('path').dirname(__filename);
const dentro = (file) => require('path').join(QUI, 'immagini', file);
const nelProgetto = (file) => require('path').join(QUI, '..', '..', file);

const immagine = (nome, larghezzaPt, altezzaPt, didascalia) => [
  new Paragraph({
    spacing: { before: 200, after: 60 },
    alignment: AlignmentType.CENTER,
    children: [new ImageRun({
      type: 'png',
      data: fs.readFileSync(dentro(nome)),
      transformation: { width: larghezzaPt, height: altezzaPt },
    })],
  }),
  new Paragraph({
    spacing: { after: 220 },
    alignment: AlignmentType.CENTER,
    children: [new TextRun({ text: didascalia, size: 17, italics: true, color: GRIGIO })],
  }),
];

// Le due fotografie affiancate, scalate alla **stessa altezza** invece che alla
// stessa larghezza: una è verticale e l'altra orizzontale, e allinearle per
// larghezza le renderebbe di dimensioni molto diverse.
const ALTEZZA_FOTO = 232;
const duefoto = (sinistra, destra, didascalia) => {
  const larghezza = (file, w, h) => Math.round(ALTEZZA_FOTO * w / h);
  const ls = larghezza(sinistra.file, sinistra.w, sinistra.h);
  const ld = larghezza(destra.file, destra.w, destra.h);
  const totale = 9360;
  const colonne = [Math.round(totale * ls / (ls + ld)), 0];
  colonne[1] = totale - colonne[0];

  const foto = (voce, w, larghezzaColonna) => new TableCell({
    width: { size: larghezzaColonna, type: WidthType.DXA },
    borders: {
      top: { style: BorderStyle.NONE }, bottom: { style: BorderStyle.NONE },
      left: { style: BorderStyle.NONE }, right: { style: BorderStyle.NONE },
    },
    margins: { top: 0, bottom: 0, left: 60, right: 60 },
    children: [new Paragraph({
      spacing: { after: 0 },
      alignment: AlignmentType.CENTER,
      children: [new ImageRun({
        type: 'jpg',
        data: fs.readFileSync(voce.file),
        transformation: { width: w, height: ALTEZZA_FOTO },
      })],
    })],
  });

  return [
    new Table({
      columnWidths: colonne,
      width: { size: totale, type: WidthType.DXA },
      borders: {
        top: { style: BorderStyle.NONE }, bottom: { style: BorderStyle.NONE },
        left: { style: BorderStyle.NONE }, right: { style: BorderStyle.NONE },
        insideHorizontal: { style: BorderStyle.NONE },
        insideVertical: { style: BorderStyle.NONE },
      },
      rows: [new TableRow({
        children: [foto(sinistra, ls, colonne[0]), foto(destra, ld, colonne[1])],
      })],
    }),
    new Paragraph({
      spacing: { before: 100, after: 220 },
      alignment: AlignmentType.CENTER,
      children: [new TextRun({ text: didascalia, size: 17, italics: true, color: GRIGIO })],
    }),
  ];
};

const doc = new Document({
  numbering: {
    config: [{
      reference: 'elenco',
      levels: [{
        level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 340, hanging: 200 } } },
      }],
    }],
  },
  sections: [{
    properties: { page: { margin: { top: 1200, bottom: 1200, left: 1200, right: 1200 } } },
    children: [
      // ── copertina ──────────────────────────────────────────────────────
      new Paragraph({ spacing: { before: 1800, after: 0 },
        children: [new TextRun({ text: 'DomusMind', bold: true, size: 64, color: BLU })] }),
      new Paragraph({ spacing: { after: 60 },
        children: [new TextRun({ text: 'Una piattaforma per agenti fisici a supporto della persona', size: 28, color: GRIGIO })] }),
      new Paragraph({
        spacing: { before: 400, after: 0 },
        border: { top: { style: BorderStyle.SINGLE, size: 6, color: BLU, space: 8 } },
        children: [new TextRun({ text: '' })],
      }),
      p('Prototipo funzionante, verificato in un’abitazione reale', { size: 22, after: 40 }),
      p('Roberto Pugliese — Innovation Manager, PerlConsulting', { size: 21, after: 20 }),
      p('21 agosto 2026', { size: 19, color: GRIGIO, after: 0 }),

      new Paragraph({ children: [new PageBreak()] }),

      // ── sintesi ────────────────────────────────────────────────────────
      h1('In sintesi'),
      pMix([
        ['DomusMind fa collaborare più dispositivi — un robot mobile, telecamere — per assistere una persona che vive sola in casa propria. Un familiare o un operatore configura ', false],
        ['cosa deve succedere e quando', true],
        [', e il sistema lo esegue da sé: ricordare le medicine, accorgersi di una presenza di notte, andare a vedere, avvisare chi di dovere.', false],
      ]),
      pMix([
        ['La caratteristica distintiva è che ', false],
        ['tutto funziona dentro casa', true],
        [". Il modello linguistico che comprende il parlato e decide le azioni gira su un computer nell’abitazione: nessuna frase, nessuna fotografia e nessun dato sanitario attraversa internet, salvo due eccezioni dichiarate ed evidenti in questo documento.", false],
      ]),
      pMix([
        ['Le procedure non sono soltanto sequenze: ', false],
        ['sanno aspettare una persona, farle una domanda e prendere strade diverse a seconda della risposta', true],
        [', e ripetersi finché qualcuno non le ferma. Si scrivono in italiano, una riga per passo, da una pagina web.', false],
      ]),
      pMix([
        ['Non è uno studio di fattibilità: è un ', false],
        ['sistema che funziona', true],
        [', costruito e provato per giorni in una casa vera, con tempi misurati sul campo e non stimati.', false],
      ]),

      h2('I numeri, misurati'),
      tabella([
        ['Cosa', 'Misurato'],
        ['Dalla persona rilevata all’arrivo del robot', '27 secondi'],
        ['Dall’ordine alla fotografia archiviata', '4 secondi'],
        ['Dalla fotografia all’email con allegato', '3 secondi'],
        ['Risposta a una domanda parlata', '2,5 secondi'],
        ['Risposta che richiede un servizio esterno', '4,5 secondi'],
        ['Rilevamento di presenza a bordo telecamera', '8 immagini al secondo'],
        ['Ciclo domanda parlata → risposta compresa', '7–12 secondi'],
        ['Persona a terra: immagini concordi su venti secondi', '93 % su 130 osservazioni'],
      ]),

      // ── il problema ────────────────────────────────────────────────────
      h1('Il problema, e perché questo approccio'),
      p('Una persona anziana che vive sola può gestire benissimo la propria giornata e avere comunque bisogno di due cose: che qualcuno le ricordi ciò che va fatto a un’ora precisa, e che qualcuno se ne accorga quando succede qualcosa di insolito. Sono bisogni continui, non emergenze, e per questo mal si adattano sia al telesoccorso — che aspetta un pulsante premuto — sia alla presenza umana continuativa, che costa quanto nessuno può permettersi.'),
      pMix([
        ['I sistemi esistenti tendono a risolvere il problema mandando tutto in cloud: microfoni sempre aperti, telecamere che trasmettono, dati che finiscono su server di altri. In una casa privata, e in particolare quando riguardano una persona fragile, ', false],
        ['sono dati particolari ai sensi dell’art. 9 del GDPR', true],
        [', e la scelta di dove vengono elaborati non è un dettaglio tecnico: è la decisione che rende il sistema difendibile o indifendibile.', false],
      ]),
      p('DomusMind nasce dalla scelta opposta: l’intelligenza sta in casa, sopra hardware che si compra normalmente.'),

      // ── cosa fa ────────────────────────────────────────────────────────
      h1('Cosa fa il sistema, oggi'),
      p('Tutto ciò che segue è stato provato su dispositivi reali in un’abitazione, non simulato.'),

      h2('Parlare con il robot'),
      p('Si chiama il robot a voce, o si tocca lo schermo. La frase viene trascritta a bordo e interpretata da un modello linguistico locale, che decide se si tratta di un comando, di una sequenza di comandi o di una domanda. Il robot risponde parlando, in italiano.'),
      citazione('«Vai in cucina e di’ che la cena è pronta» — il robot annuncia la partenza, cammina, e pronuncia la frase all’arrivo, non prima.'),

      h2('Conoscere questa casa'),
      p('Chi gestisce il sistema scrive delle note — gli orari delle medicine, i numeri utili, le abitudini — e il robot risponde a partire da quelle. Se la risposta non c’è nelle note, lo dice invece di inventarla: è una garanzia scritta nel codice, non una speranza riposta nel modello.'),

      h2('Fare le cose da solo'),
      pMix([['Tre oggetti bastano a descrivere qualunque comportamento automatico:', false]]),
      ...punti([
        [['il ', false], ['piano', true], [' — che cosa fare: un elenco di azioni, eseguite in ordine da uno o più dispositivi;', false]],
        [['il ', false], ['compito', true], [' — a che ora e in quali giorni;', false]],
        [['la ', false], ['regola', true], [' — in risposta a che cosa: un evento rilevato da un dispositivo.', false]],
      ]),
      p('Sono configurabili da una interfaccia web, senza scrivere codice, e si leggono una riga alla volta — requisito voluto, perché un sistema che agisce in casa di qualcuno deve poter essere capito da chi ci vive.'),

      h2('Accorgersi, andare a vedere, avvisare'),
      p('È lo scenario che mette in fila tutte le parti. Una telecamera intelligente rileva una presenza durante la notte; la piattaforma manda il robot nella stanza; il robot scatta una fotografia; la piattaforma invia un’email a un familiare con l’immagine allegata. Nessuno ha chiesto niente: sono tre righe di configurazione.'),

      // 1920×1200 è il pannello del temi: 8:5, non 16:9. Scalarla a 16:9
      // schiaccerebbe il volto, che è la cosa che si guarda.
      ...immagine('robot.png', 560, 350,
        'Lo schermo del robot mentre parla. Il volto cambia con quello che sta facendo — ascolta, pensa, si sposta, è arrivato — e la riga sotto dice sempre in parole di che cosa si tratta.'),

      h2('Procedure che decidono, e che aspettano'),
      p('Un piano non è soltanto una fila di azioni. Può fermarsi ad aspettare che arrivi qualcuno, fargli una domanda a cui si risponde sì o no, e prendere strade diverse a seconda di com’è andata — compreso il caso in cui la risposta non si capisce, che è il più frequente dei tre e che fa ripetere la domanda invece di tirare a indovinare.'),
      ...piano([
        'sempre:',
        '  vai all’ingresso',
        '  aspetta una persona per 90 secondi',
        '  chiedi: Vuoi fare un giro della casa?',
        '  se sì:',
        '    …accompagna, mostra, racconta…',
        '  se no:',
        '    saluta',
        '  se non ho capito:',
        '    riprova più tardi',
      ]),
      p('Si scrive così, in italiano, da una pagina web, e quello che si legge è quello che succede. L’interpretazione della risposta non è affidata al modello linguistico ma a una funzione verificabile: un verdetto deve essere prevedibile e ripetibile, non dipendere da come gira il modello quel giorno.'),
      p('Una procedura che si ripete gira finché qualcuno non la ferma — a voce, da un pulsante, o da sé se fallisce tre volte di seguito. Il robot si accorge anche se la persona che stava accompagnando se n’è andata, e in quel caso rinuncia al resto del giro invece di continuare a parlare a una stanza vuota.'),

      ...immagine('piattaforma-programmazione.png', 600, 323,
        'Una procedura salvata, con i suoi passi e i dispositivi che sanno eseguirla. Chi la modifica la ritrova scritta come l’aveva battuta, una riga per passo.'),

      h2('Mostrare, non solo dire'),
      p('Il robot riproduce video, immagini e brani audio presi da una libreria che sta sulla piattaforma: un contenuto si aggiunge o si sostituisce da web, senza toccare il robot. Video e immagini prendono lo schermo al posto del volto; la musica lo lascia dov’è, perché una faccia che sparisce mentre parte una canzone è uno schermo nero che non spiega nulla. Il robot resta in ascolto durante la riproduzione, e «basta» detto a voce la interrompe.'),

      h2('Sapere le cose di questo posto'),
      p('Le note di conoscenza e i contenuti possono essere legati a un luogo. In una casa il robot le tiene tutte, mettendo davanti quelle della stanza in cui si trova: «dove sono le medicine?» deve funzionare anche dal soggiorno.'),
      pMix([
        ['Esiste però una seconda modalità, pensata per gli ambienti espositivi, in cui il robot risponde ', false],
        ['soltanto', true],
        [' con la conoscenza del punto in cui si trova — e quando gli si chiede di qualcos’altro dice che bisogna andare a vederlo, invece di ricostruirlo a memoria. È il comportamento che serve a una guida: sposta la persona verso l’oggetto giusto anziché esaurire la conversazione dove sta.', false],
      ]),

      h2('Custodire qualcosa sotto chiave'),
      p('Il robot può portare due cassetti con serratura. Chi deve prelevare ciò che contengono digita un codice su un tastierino sullo schermo: il codice non viene mai pronunciato, non lascia il robot, e sul disco non è conservato in chiaro. Mentre un cassetto è aperto il robot si rifiuta di muoversi, e dopo un tempo stabilito lo richiude da sé.'),
      pMix([
        ['Il codice ', false],
        ['non è a disposizione del modello linguistico', true],
        [', e nemmeno l’apertura: è una capacità che si può usare solo dentro una procedura scritta da una persona. Il sistema, non avendo un sensore sul cassetto, dichiara «comandato aperto» e mai «aperto» — sa di aver dato l’ordine, non com’è finita.', false],
      ]),

      h2('Accorgersi di una persona a terra'),
      p('La telecamera intelligente riconosce, a bordo e senza trasmettere immagini, una persona che si trova sotto il piano del pavimento — non un fotogramma isolato, ma una condizione che dura almeno venti secondi ed è confermata da una maggioranza di osservazioni. Il pavimento non è una soglia in centimetri ma un piano inclinato nello spazio, misurato per ciascuna telecamera con una procedura di mezzo minuto.'),
      p('Serve tararla su ogni installazione, e non è una precauzione: due telecamere identiche nella stessa stanza hanno dato inclinazioni diverse quasi del doppio, perché dipendono da quanto sono alte e da come sono orientate.'),

      h2('Videochiamare un familiare'),
      p('Il robot può avviare una videochiamata verso un contatto, chiamandolo per nome, e la piattaforma può chiuderla da remoto. Ogni chiamata, in entrata o in uscita, viene registrata: chi vive in quella casa può verificare quando è stata aperta una telecamera e in che verso.'),

      ...immagine('piattaforma-regole.png', 600, 295,
        'Una regola si legge come una frase: quando la telecamera rileva una presenza, fra le 23 e le 6, il robot esegue la ronda notturna.'),

      new Paragraph({ children: [new PageBreak()] }),

      // ── architettura ───────────────────────────────────────────────────
      h1('Come è fatto'),
      pMix([
        ['Il sistema è diviso in due metà, e la divisione è la ragione per cui può crescere: ', false],
        ['i dispositivi non contengono intelligenza', true],
        ['. Dichiarano che cosa sanno fare, eseguono, riferiscono l’esito. Tutto il ragionamento sta nella piattaforma.', false],
      ]),
      tabella([
        ['Componente', 'Ruolo'],
        ['Robot mobile (temi)', 'Ascolta, parla, si muove fra le stanze, fotografa, videochiama, riproduce contenuti, custodisce due cassetti a chiave'],
        ['Telecamera di profondità (OAK-D)', 'Riconosce una presenza e una persona a terra eseguendo i modelli a bordo, fotografa'],
        ['Telecamera di rete (esterno)', 'Sorveglia il giardino; l’analisi avviene in casa, sul flusso locale'],
        ['Piattaforma (computer di casa)', 'Comprende, decide, coordina, conserva, avvisa'],
      ]),
      pMix([
        ['Ogni dispositivo si presenta con un ', false],
        ['manifest', true],
        [': l’elenco di ciò che sa fare, con quali parametri, e di ciò che sa segnalare. La piattaforma non contiene nulla di specifico per un modello di robot. Aggiungere un dispositivo di tipo nuovo è scrivere un piccolo adattatore — verificato aggiungendo la telecamera senza modificare una riga della piattaforma.', false],
      ]),

      ...duefoto(
        { file: nelProgetto('robotemi.jpeg'), w: 1148, h: 2040 },
        { file: nelProgetto('oak-d.jpeg'), w: 2040, h: 1148 },
        'I due dispositivi installati nell’abitazione di prova. Sullo schermo del robot, l’applicazione in attesa di essere chiamata.',
      ),

      ...immagine('architettura.png', 620, 346,
        'L’architettura: tutto risiede e viene elaborato nell’abitazione. Aggiungere una telecamera per stanza, o un secondo robot, non cambia il nucleo.'),

      h2('Tre barriere prima che qualcosa si muova'),
      p('Un modello linguistico può sbagliare. Fra la sua decisione e un robot che si muove in casa di qualcuno ci sono tre controlli indipendenti:'),
      ...punti([
        'il nome dell’azione e i suoi parametri devono esistere nel manifest di quel dispositivo;',
        'una azione che comporta movimento richiede che qualcuno abbia davvero chiesto di muoversi — misurato: un modello piccolo, senza questo controllo, fa partire il robot su una frase di cortesia;',
        'il robot rilegge la destinazione sulla mappa reale prima di partire, e rifiuta se non esiste più.',
      ]),
      pMix([
        ['Analogamente, una videochiamata parte solo se la persona da chiamare è stata ', false],
        ['nominata', true],
        [', e le azioni che scrivono su sistemi esterni non sono a disposizione del modello conversazionale: si usano solo dentro un piano scritto da una persona.', false],
      ]),

      // ── riservatezza ───────────────────────────────────────────────────
      h1('Riservatezza e trattamento dei dati'),
      p('È il punto su cui il sistema è stato progettato per primo, non adattato in seguito.'),
      ...immagine('piattaforma-panoramica.png', 600, 248,
        'L’interfaccia di amministrazione: dispositivi, capacità dichiarate, stato del modello linguistico in esecuzione locale.'),
      tabella([
        ['Dato', 'Dove vive'],
        ['Parlato e trascrizioni', 'Sul robot e sul computer di casa. Non escono'],
        ['Fotografie', 'Sul disco di casa, visibili solo previo accesso. Si conservano le ultime 200 per dispositivo e si eliminano una a una'],
        ['Note sulla persona', 'Nel database locale'],
        ['Rilevamento di presenza', 'Eseguito a bordo della telecamera: segnala «persona rilevata» senza trasmettere alcuna immagine'],
        ['Modello linguistico', 'In esecuzione sul computer di casa'],
      ]),
      pMix([['Le eccezioni sono due, entrambe deliberate e dichiarate:', false]]),
      ...punti([
        [['l’', false], ['email di avviso', true], [' porta con sé la fotografia: serve a raggiungere chi in quel momento non è in casa, e quella immagine transita dal fornitore di posta;', false]],
        [['la ', false], ['videochiamata', true], [' passa dai server del produttore del robot, come qualunque videochiamata.', false]],
      ]),
      p('Il rilevamento di presenza è spento all’avvio e si accende solo su decisione esplicita, a mano o a un orario stabilito; lo stato «la telecamera sta guardando» è visibile in cima alla pagina del dispositivo, così che chi vive in quella casa possa verificarlo in qualunque momento senza chiedere a nessuno.'),

      // ── limiti ─────────────────────────────────────────────────────────
      h1('Che cosa il sistema non fa'),
      p('Dichiararlo fa parte del progetto quanto le funzioni.'),
      ...punti([
        [['Non è un dispositivo medico', true], [' e non valuta condizioni cliniche. Segnala a una persona che c’è qualcosa da guardare.', false]],
        [['Non è un rilevatore di cadute', true], ['. Riconosce una ', false], ['postura', true], [' — una persona che sta sotto il piano del pavimento e ci resta — non il momento in cui è caduta, che è un fatto che si svolge nel tempo. Per questo la segnalazione si chiama «persona a terra» e non «caduta», e il messaggio di avviso dice «guarda questa fotografia».', false]],
        [['Non riconosce una persona seduta.', true], [' Chi è seduto per terra o su una sedia bassa sta fra i due casi verificati — in piedi e disteso — e nessuna soglia li separa. È il limite di ciò che una sagoma può dire, non un difetto da correggere.', false]],
        [['Non sostituisce la presenza umana.', true], [' Riduce la frequenza con cui serve esserci, non la necessità che qualcuno ci sia.', false]],
        [['Non sente sempre.', true], [' Il riconoscimento della parola di attivazione appartiene al robot e non è regolabile; per questo esiste anche il tocco sullo schermo.', false]],
        [['Richiede un computer sempre acceso.', true], [' Un’attività programmata alle otto del mattino non parte su una macchina che dorme.', false]],
      ]),

      // ── stato ──────────────────────────────────────────────────────────
      h1('Stato di maturità'),
      pMix([
        ['Il sistema è un ', false],
        ['prototipo funzionante verificato in un’abitazione reale', true],
        [', non un prodotto. Ha una interfaccia di amministrazione completa, una suite di collaudi automatici, e una documentazione che registra ogni difetto incontrato e la sua causa — perché è stato costruito anche per essere insegnato.', false],
      ]),
      p('Quello che manca per un uso continuativo presso terzi non è di natura architetturale: un computer dedicato al posto del portatile, un periodo di osservazione prolungato, e la valutazione d’impatto sulla protezione dei dati che un impiego reale richiede.'),

      h2('Direzioni di sviluppo già studiate'),
      ...punti([
        [['il ', false], ['ruolo di guida in un ambiente espositivo', true], [' — una sala, uno showroom, un museo: il robot attende all’ingresso, propone un percorso a chi arriva e risponde sull’oggetto davanti a cui si trova. Tutte le parti necessarie esistono e sono state provate in casa; manca la prova sul posto, dove pesano il rumore ambientale, il pavimento riflettente e la copertura di rete;', false]],
        'integrazione con i sistemi informativi di una struttura assistenziale, già possibile: la piattaforma sa collegarsi a fonti dati esterne tramite protocollo aperto;',
        'ulteriori tipi di dispositivo, che il progetto accoglie senza modifiche al nucleo — verificato con un secondo robot e con più telecamere, ciascuna associata a una stanza.',
      ]),

      // ── scheda ─────────────────────────────────────────────────────────
      h1('Scheda tecnica'),
      tabella([
        ['Voce', 'Dettaglio'],
        ['Robot', 'temi V2, applicazione dedicata in Kotlin; 21 capacità dichiarate'],
        ['Telecamere di profondità', 'Luxonis OAK-D, due unità, rilevamento eseguito sul processore della telecamera'],
        ['Telecamere di rete', 'Due unità da esterno, analisi eseguita in casa sul flusso locale'],
        ['Cassetti', 'Serratura a servocomando su microcontrollore, collegata al robot via seriale'],
        ['Piattaforma', 'Python, interfaccia web di amministrazione, base dati locale'],
        ['Modello linguistico', 'Open weights, in esecuzione locale (20 miliardi di parametri)'],
        ['Rete', 'Solo LAN domestica. Nessuna porta in ascolto sui dispositivi'],
        ['Integrazioni', 'Posta elettronica; fonti dati esterne via protocollo aperto (MCP), ricerca sul web con la fonte di ogni estratto'],
        ['Collaudi automatici', '201 fra piattaforma e applicazione del robot'],
      ]),

      new Paragraph({
        spacing: { before: 400 },
        border: { top: { style: BorderStyle.SINGLE, size: 6, color: 'D0D0D0', space: 10 } },
        children: [new TextRun({
          text: 'Documento redatto il 21 agosto 2026. I tempi riportati sono misurazioni effettuate sui dispositivi reali durante le prove, non stime.',
          size: 18, italics: true, color: GRIGIO,
        })],
      }),
    ],
  }],
});

Packer.toBuffer(doc).then((buf) => {
  fs.writeFileSync(process.argv[2] || 'DomusMind.docx', buf);
  console.log('scritto');
});
