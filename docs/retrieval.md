# Retrieval sul ricettario dell'Artusi (lezione 7)

Pipeline di ingestion e ricerca semantica, senza modello generativo. Spec: `docs/superpowers/specs/2026-11-30-rag-ingestion-design.md`; piano: `docs/superpowers/plans/2026-11-30-rag-ingestion.md`.

## Scelte principali

| Scelta | Valore | Perché |
|---|---|---|
| Corpus | Artusi, *La scienza in cucina e l'arte di mangiar bene*, Project Gutenberg n. 59047, in `data/artusi.txt` (non versionato) | corpus del laboratorio |
| Documenti | 790 ricette numerate + 13 introduzioni di capitolo (tipo `introduzione`) | ogni passaggio ha una fonte citabile; le introduzioni («Qualità e stagione dei pesci», arrosti allo spiedo…) contengono conoscenza pratica che altrimenti andrebbe persa |
| Esclusi | frontespizio, prefazioni, igiene, appendice, menù, indice finale | l'indice ripete tutti i titoli e vincerebbe sulle ricette; menù e appendice sono elenchi di nomi senza procedimento |
| Capitoli | elenco fisso dei 23 capitoli dell'indice del libro | dentro le ricette ci sono righe maiuscole che non sono capitoli («RICETTA A», «PASTA FROLLA») |
| Pulizia | righe spezzate a ~70 caratteri riunite; dosi una per riga; corsivi `_…_` e separatori tolti; rimandi «(vedi N. 323)» tenuti | ogni regola corrisponde a un difetto osservato nel file |
| Chunking | per ricetta: paragrafi interi fino a 1200 caratteri, riempimento a frasi solo quando serve, overlap di frasi intere fino a 200 caratteri | «combinazione frequente» della slide 15; stessi valori della valutazione della slide 22, per confrontarsi; 576 ricette su 790 restano in un chunk solo |
| Titolo nel testo indicizzato | no (fino alla modifica B) | la modifica B lo aggiunge e va misurata |
| Embedding | `text-embedding-nomic-embed-text-v1.5` in LM Studio, 768 dimensioni, prefissi `search_document: ` / `search_query: ` | prefissi con cui il modello è addestrato; modello, dimensione e prefissi registrati nei metadati della collezione: un cambio blocca l'ingestion (serve `--ricrea`) |
| Qdrant | servizio `qdrant` di Compose, `qdrant/qdrant:v1.17.1`, volume `qdrant_data`, host `127.0.0.1:6335` | la 6333 dell'host era occupata dal Qdrant di un altro progetto |
| ID dei punti | `uuid5` dell'id del passaggio (`89.1`, `intro-piatti-di-pesce.0`) + upsert | una seconda ingestion non duplica; i punti che il chunking non produce più vengono rimossi |
| Impronta | SHA-256 di modello + testo inviato all'embedder, nel payload | l'embedding si ricalcola solo se il testo indicizzato cambia (modifica A: 0 ricalcoli; modifica B: tutti, senza ricreare la collezione) |
| Ricerca | top-k (predefinito 5, massimo 10 imposto dal codice), filtro per capitolo durante la ricerca | slide 17 e 20 |

## Le due ingestion (2026-11-30)

```powershell
docker compose up -d qdrant
python -m rag.ingest
python -m rag.ingest
```

| Esecuzione | Embedding calcolati | Riusati | Punti prima | Punti dopo | Tempo |
|---|---|---|---|---|---|
| prima | 1116 | 0 | 0 | 1116 | 133 s |
| seconda | 0 | 1116 | 1116 | 1116 | 7 s |

Stesso numero di punti dopo la seconda esecuzione, nessun duplicato. La collezione `ricette` ha 1116 punti, vettori da 768 con distanza coseno, indici su `capitolo` e `tipo`, e nei metadati il modello e i prefissi.

## Valutazione di partenza

Comando: `python -m rag.valuta --out docs/valutazioni/partenza.md` (k = 5, senza filtri, titolo non indicizzato). Tabella completa in `docs/valutazioni/partenza.md`.

| # | Domanda | Fonte attesa | Posizione (k=5) | Posizione (k=10) | Score fonte | Score migliore |
|---|---|---|---|---|---|---|
| 1 | Quanta farina serve per 400 grammi di patate negli gnocchi? | ricetta 89 | 1 | 1 | 0,772 | 0,772 |
| 2 | Che vino si usa per il pollo alla cacciatora? | ricetta 208 | assente | assente | — | 0,723 |
| 3 | Come si chiama il cacciucco sulle coste dell'Adriatico? | ricette 455–456 | 1 | 1 | 0,798 | 0,798 |
| 4 | Quanti cappelletti bastano a un mangiatore moderato? | ricetta 7 | 1 | 1 | 0,749 | 0,749 |
| 5 | Perché gli gnocchi possono sciogliersi nell'acqua? | ricetta 89 | assente | 6 | 0,718 | 0,740 |
| 6 | Che cosa si mette nel riso per farlo diventare giallo come a Milano? | ricette 78–80 | assente | 8 | 0,738 | 0,747 |
| 7 | Come si fa crescere un panettone fatto in casa senza lievito di birra? | ricetta 604 | assente | assente | — | 0,775 |
| 8 | Per un buon brodo la carne va messa in acqua fredda o già calda? | ricetta 1 | 1 | 1 | 0,766 | 0,766 |
| 9 | In quale periodo dell'anno la sogliola è al meglio? | introduzione «Piatti di pesce» | assente | assente | — | 0,738 |
| 10 | Qual è la ricetta del tiramisù? | nessuna | — | — | — | 0,736 |
| 11 | Come si cucina la paella valenciana? | nessuna | — | — | — | 0,701 |

Riepilogo con k = 5: fonte trovata in **4 su 9** domande con risposta, MRR 0,444; score migliore medio 0,757 con risposta e 0,719 senza. Con k = 10 (`--k 10`, `docs/valutazioni/partenza-k10.md`): 6 su 9, MRR 0,477.

Osservazioni:
- Confronto con la slide 22 (stesso modello, stessi 1200/200): domanda 1 al primo posto (0,772 contro 0,777), domande 2 e 5 assenti anche lì con score migliori quasi uguali (0,723 e 0,740 contro 0,724 e 0,742), tiramisù 0,736 contro 0,735. La domanda 4 qui è al primo posto (nella slide al quarto): il chunk con «A un mangiatore discreto bastano due dozzine» resta intero.
- **Nessuna soglia possibile:** le domande senza risposta prendono score (0,736 e 0,701) dentro l'intervallo di quelle con risposta (0,718–0,798). Lo score da solo non dice se il corpus contiene la risposta.
- Le domande 5 e 6 sono nei primi 10 ma non nei primi 5: il passaggio c'è, ma passaggi vicini per argomento lo superano.
- Le domande 7 e 9 usano parole lontane dal testo («senza lievito di birra» contro «cremor di tartaro e bicarbonato»; «periodo dell'anno» contro «d'inverno»): con il solo testo del chunk non si trovano.

## Due query commentate

**1. Filtro per capitolo.** `python -m rag.ricerca "Come si frigge il pollo?" --capitolo Fritti --k 3`

| Rango | Score | Passaggio | Ricetta |
|---|---|---|---|
| 1 | 0,750 | 209.0 | 209. Pollo fritto coi pomodori — Fritti (1/1) |
| 2 | 0,737 | 176.1 | 176. Fritto alla romana I — Fritti (2/2) |
| 3 | 0,719 | 216.0 | 216. Testicciuola d'agnello — Fritti (1/1) |

Tutti i risultati sono del capitolo Fritti: il filtro è applicato durante la ricerca, quindi arrivano 3 risultati anche se nel corpus intero altri passaggi sarebbero più vicini. Il primo risponde davvero (pollo a pezzi fritto nel lardo); il secondo e il terzo parlano di friggere, ma non di pollo: lo score non è una misura di correttezza.

**2. La fonte mancata.** `python -m rag.ricerca "Che vino si usa per il pollo alla cacciatora?"`

Primi 5: 209.0 Pollo fritto coi pomodori (0,723), 455.0 Cacciucco I (0,716), 264.0 Pollo colla marsala (0,713), 539.0 Pollo ripieno arrosto (0,710), 574.1 Biscotto alla sultana (0,706). La ricetta 208 non c'è: la parola «cacciatora» sta solo nel titolo, che non è nel testo indicizzato, e il vino compare come «Giovese od altro vino rosso». Neppure con `--capitolo Fritti --k 10` sale nei primi posti: è nona (0,662). Il recupero sbaglia per un motivo di ingestion, non di ricerca: è il caso che la modifica B deve correggere.

## Modifica A — campo `contiene_dosi` e filtro sulle dosi

`contiene_dosi` è vero se il chunk contiene almeno una riga di un elenco delle dosi (rientro di 2 spazi nel testo originale; i versi non contano). Sul corpus: **386 chunk su 1116**. Filtro `solo_dosi` in `cerca` e `--solo-dosi` nella riga di comando, applicato durante la ricerca e combinabile con `--capitolo`; indice bool sul payload.

**Ingestion dopo la modifica** (sulla collezione di partenza, 2026-11-30):

```
Embedding calcolati: 0, riusati: 1116
Punti: prima 1116, dopo 1116 (aggiunti 0, aggiornati 1116, rimossi 0)
```

In 21 s tutti i punti hanno ricevuto il campo **senza ricalcolare gli embedding** (il testo indicizzato non è cambiato, quindi l'impronta è la stessa: si aggiorna solo il payload). La collezione ha ora gli indici `tipo`, `capitolo` (keyword) e `contiene_dosi` (bool); il conteggio con il filtro `contiene_dosi = true` dà 386.

**Valutazione dopo A:** `python -m rag.valuta --filtri --out docs/valutazioni/dopo-a.md` (le domande 1 e 7 usano `solo_dosi`). Risultato identico alla partenza: 4 su 9, MRR 0,444 (con k = 10: 6 su 9). Domanda per domanda:

| # | Senza filtro (primi 5) | Con `solo_dosi` (primi 5) | Effetto |
|---|---|---|---|
| 1 gnocchi | 89.0 ✓, 29.0 ✓, 366.0 ✓, 512.0 ✓, 14.0 ✗ | 89.0 ✓, 29.0 ✓, 366.0 ✓, 512.0 ✓, 158.0 ✓ | la fonte era già prima; il filtro sostituisce l'unico passaggio senza dosi |
| 7 panettone | 182.0 ✓, 563.1 ✗, 344.0 ✓, 606.1 ✗, 598.0 ✓ | 182.0 ✓, 344.0 ✓, 598.0 ✓, 562.0 ✓, 596.1 ✓ | i passaggi senza dosi spariscono, ma la ricetta 604 non sale nemmeno nei primi 10 |

(✓ = il passaggio contiene dosi.) Il filtro fa quello che promette: con `solo_dosi` tutti i risultati hanno le dosi, al massimo k. Non migliora le domande del set, per due motivi diversi: la domanda 1 aveva già la fonte al primo posto, la 7 fallisce per il vocabolario («senza lievito di birra» contro «cremor di tartaro e bicarbonato»), e un filtro sui metadati non rende recuperabile un chunk che la similarità non avvicina (slide 17, «limite»). È utile quando la domanda chiede proprio una dose e i passaggi narrativi della stessa ricetta occupano i primi posti.
