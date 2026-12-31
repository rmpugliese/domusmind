package it.agentifisici.totem.azioni

/**
 * Com'è andata un'azione.
 *
 * Sul robot questo enum vive dentro `RobotExecutor.kt`, insieme al codice che
 * muove le ruote. Qui sta da solo, perché è l'unica parte di quel file che ha
 * senso su un apparecchio senza ruote — e tre righe copiate costano meno di
 * una dipendenza che si porta dietro un SDK.
 *
 * `ABORTED` e `TIMEOUT` non li usa nessuno, per ora: restano perché sono i
 * nomi che la piattaforma già conosce, e un vocabolario comune fra i
 * dispositivi vale più di tre righe risparmiate.
 */
enum class Esito { SUCCESS, FAILED, ABORTED, TIMEOUT }
