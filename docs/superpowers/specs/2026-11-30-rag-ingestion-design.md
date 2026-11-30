# Lezione 7 — RAG: ingestion e ricerca semantica sul ricettario

## 1. Intento

Lezione 7 (slide 2, 24–29): costruire un indice vettoriale ripetibile a partire da un corpus di documenti e recuperare i passaggi pertinenti a una domanda, con la loro fonte. Il retrieval resta isolato: il modello generativo non entra in gioco (arriva nella lezione 8, dove la ricerca diventa il tool `search_documents`). Questa spec prepara già ciò che la lezione 8 userà (funzione di ricerca riusabile, id citabile stabile), senza anticiparne il server MCP.

Corpus: Pellegrino Artusi, *La scienza in cucina e l'arte di mangiar bene*, Project Gutenberg n. 59047 (file `Ricettario.txt` scaricato dall'utente, da copiare in `data/artusi.txt`, escluso da Git).

Evidenze richieste (slide 27–29): specifica e piano nella repository; test superati con i servizi spenti; stesso numero di punti dopo due ingestion; tabella della valutazione di partenza; modifiche A (metadati) e B (titolo nel testo indicizzato) con test, commit e valutazione prima e dopo; `docs/retrieval.md` con conteggi, tre valutazioni e due query commentate. Criterio di completamento: dato un risultato si sanno indicare ricetta, capitolo e posizione del chunk; l'ingestion si riesegue senza duplicati; ogni scelta della spec è motivata.

## 2. Obiettivi, non obiettivi, anti-obiettivi

- **Obiettivi:** lettura e pulizia del corpus (790 ricette numerate senza buchi, 23 capitoli, 13 introduzioni di capitolo); chunking configurabile; embedding con il modello di LM Studio letto dalla configurazione, lo stesso per documenti e domande; collezione Qdrant con ID stabili, payload con testo e metadati, indici sui campi filtrati, modello registrato nella collezione e cambio bloccato; ingestion come script separato, ripetibile senza duplicati; ricerca top-k con massimo imposto dal codice e filtro per capitolo durante la ricerca; valutazione riproducibile su domande con fonte attesa; modifiche A e B; test senza LM Studio né Qdrant.
- **Non obiettivi:** server MCP di ricerca, aggancio all'agente, citazioni, astensione, riscrittura, reranking, soglie (lezione 8); ingestion eseguita in un container; formati diversi dal testo; altri corpus; confronto tra strategie di chunking e modello multilingue (estensioni della slide 29, eventualmente dopo).
- **Anti-obiettivi:** ID casuali o duplicati dopo una seconda ingestion; passaggi senza fonte identificabile; testo dell'indice finale, dei menù o dell'appendice nei risultati; il nome del modello di embedding scritto nel codice; test che richiedono servizi accesi; modifiche al comportamento dell'agente, del back-end o del front-end.

## 3. Approcci considerati (scelte dell'utente)

- **Chunking — A, per ricetta (scelto):** ogni ricetta è un documento; paragrafi interi raggruppati fino alla dimensione massima, riempimento a frasi solo quando un paragrafo non ci sta, overlap a frasi intere. È la «combinazione frequente» della slide 15. Scartato B, finestra fissa sull'intera ricetta: taglia dosi e procedimenti a metà (nella simulazione produceva anche chunk spezzati, per esempio uno di 175 caratteri nei cappelletti).
- **Introduzioni dei capitoli — 3, documenti a parte (scelto):** le 13 introduzioni (13.425 caratteri, per esempio «Qualità e stagione dei pesci», gli arrosti allo spiedo) diventano documenti di tipo `introduzione`. Scartate: 1, lasciarle fuori (perde informazione che il libro contiene; nella lezione 8 una domanda su di esse sarebbe un'astensione sbagliata, e aggiungerle dopo costringerebbe a cambiare id, controllo delle citazioni e test); 2, attaccarle alla prima ricetta del capitolo (fonte falsa).
- **Ripetizione dell'ingestion — ID stabili e upsert (strategia A della slide 18):** obbligata dalla modifica B, che chiede di ricalcolare i chunk senza ricreare la collezione. La ricostruzione completa resta solo come comando esplicito (`--ricrea`) per cambiare modello.
- **Parametri di partenza:** 1200 caratteri e overlap 200, gli stessi della valutazione reale della slide 22 (confronto diretto con quei risultati). Simulazione sul corpus: 600 → 2094 chunk, 186 ricette su 790 in un chunk solo, gnocchi in 4 pezzi; 1200 → 1096 chunk, 575 ricette in un chunk solo; 2000 → 873 chunk ma ricette lunghe che mescolano procedimento e aneddoti. Budget per la lezione 8: top-k 5 × 1200 ≈ 1500–1700 token per ricerca. Sono valori di partenza da misurare, non dimostrati ottimali.

## 4. Corpus e pulizia

- **File:** `CORPUS_FILE` (predefinito `data/artusi.txt`), UTF-8 con a capo CRLF o LF. Si considera solo il testo fra la riga isolata `RICETTE` (la prima dopo il marcatore `*** START OF THE PROJECT GUTENBERG EBOOK`) e la riga isolata `APPENDICE` che segue la ricetta 790. Restano quindi fuori intestazione e licenza di Gutenberg, frontespizio, prefazioni, «Alcune norme d'igiene», appendice «Cucina per gli stomachi deboli», «Note di pranzi», indice finale.
- **Capitoli:** elenco fisso dei 23 capitoli nel codice, con la riga in maiuscolo del testo e il nome leggibile dell'indice del libro: Brodi, gelatina e sughi; Minestre in brodo; Minestre asciutte e di magro; Principii; Salse; Uova; Paste e pastelle; Ripieni; Fritti; Lesso; Tramessi; Umidi; Rifreddi; Erbaggi e legumi; Piatti di pesce; Arrosti; Pasticceria; Torte e dolci al cucchiaio; Siroppi; Conserve; Liquori; Gelati; Cose diverse. Un'intestazione di capitolo è una riga identica alla forma maiuscola, senza rientro. La riga `MINESTRE` (capitolo padre delle due minestre) apre solo un'introduzione. Le altre righe in maiuscolo («RICETTA A», «PASTA FROLLA», «QUALITÀ E STAGIONE DEI PESCI», «UN AMMIRATORE») sono testo del documento in cui si trovano.
- **Ricette:** riga `N. Titolo` senza rientro, con N uguale al numero atteso (1, 2, 3… in ordine). Le righe di questa forma con numero fuori sequenza (per esempio una frase del testo che inizia con «137.») sono testo. Il documento finisce alla ricetta successiva, all'intestazione di capitolo successiva o ad `APPENDICE`.
- **Introduzioni:** il testo fra un'intestazione di capitolo (o `MINESTRE`) e la prima ricetta, se non vuoto. Sono 13: Minestre, Principii, Salse, Uova, Tramessi, Umidi, Erbaggi e legumi, Piatti di pesce, Arrosti, Torte e dolci al cucchiaio, Siroppi, Conserve, Gelati.
- **Controllo del corpus:** l'ingestion si ferma con un messaggio chiaro (nessun traceback) se le ricette non sono esattamente 1…790 o se un capitolo dell'elenco non compare una e una sola volta; stampa anche quante introduzioni ha trovato. Le funzioni di lettura ricevono i numeri attesi come parametri, così i test usano un estratto piccolo.
- **Pulizia** (ogni regola corrisponde a un difetto osservato nel file):
  - a capo normalizzati a LF, spazi in coda tolti;
  - paragrafo = righe consecutive non vuote;
  - paragrafo in cui tutte le righe sono rientrate = elenco, tenuto riga per riga (rientro tolto); se la prima riga ha rientro di 2 spazi è un **elenco delle dosi** e le righe con rientro di 4 o più spazi si uniscono alla dose precedente con uno spazio (es. «Una zampa di vitella di latte, oppure grammi 150 di zampa di vitella.»); i versi (rientro maggiore) restano righe;
  - paragrafo normale: righe unite con uno spazio, spazi multipli ridotti a uno;
  - segni del corsivo tolti: `_balsamella_` → `balsamella`;
  - righe composte solo da `—`, `-`, `.` e spazi (separatori, puntini dei versi) tolte;
  - i rimandi «(vedi N. 323)» restano.

## 5. Chunking

Parametri `CHUNK_SIZE` (predefinito 1200, caratteri) e `CHUNK_OVERLAP` (predefinito 200), validati: intero ≥ 200 il primo, intero ≥ 0 e minore della metà di `CHUNK_SIZE` il secondo.

Algoritmo per ogni documento, deterministico:
1. Unità = paragrafi puliti; fra due paragrafi nello stesso chunk c'è una riga vuota.
2. Un paragrafo che sta nel chunk corrente si aggiunge intero.
3. Se non ci sta e il chunk corrente è lungo almeno metà di `CHUNK_SIZE`, il chunk si chiude e il paragrafo apre il successivo (preceduto dall'overlap, se insieme stanno nel limite; altrimenti senza overlap).
4. Altrimenti (chunk corrente corto, o paragrafo più lungo di `CHUNK_SIZE`) il paragrafo si aggiunge **a frasi** (divise dopo `.`, `!`, `?`, `»`, `;` seguiti da spazio) e il chunk si chiude quando la frase successiva non ci sta. Un elenco si divide alle righe, non alle frasi. Una singola frase più lunga di `CHUNK_SIZE` si divide fra parole.
5. **Overlap:** il nuovo chunk inizia con le ultime frasi intere (o righe d'elenco) del chunk precedente la cui lunghezza totale non supera `CHUNK_OVERLAP`; vuoto se l'ultima frase da sola lo supera.
6. Nessun chunk supera `CHUNK_SIZE`; un documento corto è un solo chunk; nessun chunk è fatto solo di overlap.

Con i valori predefiniti la simulazione sul corpus dà circa 1100 chunk (575 ricette in un chunk solo). Il titolo **non** entra nel testo del chunk.

## 6. Payload e ID

| Campo | Esempio | A che cosa serve |
|---|---|---|
| `tipo` | `ricetta` / `introduzione` | distinguere i documenti; filtrare |
| `documento_id` | `ricetta-089` / `intro-piatti-di-pesce` | identificare il documento |
| `numero` | `89` / `null` | citare la ricetta |
| `titolo` | `Gnocchi di patate` / `Introduzione: Piatti di pesce` | fonte leggibile |
| `capitolo` | `Minestre asciutte e di magro` / `null` (solo introduzione «Minestre») | fonte; filtro |
| `posizione` | `1` | ordine nel documento (da 0); chunk adiacenti |
| `n_chunk` | `2` | quanti chunk ha il documento |
| `id_passaggio` | `89.1` / `intro-piatti-di-pesce.0` | id breve e stabile, citabile nella lezione 8 |
| `testo` | testo originale del chunk | ciò che la ricerca restituisce |
| `fonte` | `Pellegrino Artusi, La scienza in cucina e l'arte di mangiar bene (1891), Project Gutenberg n. 59047` | citazione completa |
| `impronta` | SHA-256 del testo inviato all'embedder + nome del modello | sapere se l'embedding va ricalcolato |
| `contiene_dosi` | `true` | modifica A (sez. 11) |

- Slug dell'introduzione: nome del capitolo in minuscolo, senza accenti, spazi e virgole → trattini (`intro-torte-e-dolci-al-cucchiaio`); per `MINESTRE` → `intro-minestre`.
- **ID del punto:** `uuid5(NAMESPACE, id_passaggio)` con un `NAMESPACE` UUID fisso nel codice. Stesso chunk (stesso documento e posizione) → stesso ID.

## 7. Embedding

- Modello da `EMBEDDING_MODEL` (obbligatoria; nel `.env.example` `text-embedding-nomic-embed-text-v1.5`, l'identificativo restituito da `/v1/models`), sullo stesso server di LM Studio (`LMSTUDIO_BASE_URL`). Prima di calcolare vettori si verifica che il modello compaia in `/v1/models`, come già fa l'agente per il modello di chat; altrimenti errore con l'elenco dei modelli disponibili.
- Chiamate `POST /v1/embeddings` con il client `openai` già presente, a lotti di `EMBEDDING_BATCH` testi (predefinito 32).
- Prefissi del modello nomic: `EMBEDDING_PREFIX_DOCUMENTO` (predefinito `search_document: `) davanti ai testi dei chunk, `EMBEDDING_PREFIX_DOMANDA` (predefinito `search_query: `) davanti alle domande. Vuoti = nessun prefisso.
- Errori previsti (LM Studio spento, modello mancante, risposta senza vettori o con dimensioni diverse fra loro) → messaggio in italiano, uscita con codice 1, nessun traceback.

## 8. Qdrant e collezione

- Servizio `qdrant` in `compose.yaml`: immagine `qdrant/qdrant:v1.17.1` (la versione già scaricata), porta `127.0.0.1:6335:6333` (API e dashboard `/dashboard`; sull'host la 6333 è occupata dal Qdrant di un altro progetto, stesso criterio del db su 5433), volume `qdrant_data:/qdrant/storage`. Si avvia con `docker compose up -d qdrant`. Diventa il quinto servizio di `docker compose up` (vedi sez. 16).
- Dipendenza nuova: `qdrant-client==1.17.1` (stessa versione del server) in `requirements.txt`; non entra in `requirements-backend.txt` né `requirements-frontend.txt`.
- Collezione `RAG_COLLECTION` (predefinita `ricette`), indirizzo `QDRANT_URL` (predefinito `http://127.0.0.1:6335`), distanza coseno, dimensione = quella dei vettori del modello.
- **Metadati della collezione** (campo `metadata` di Qdrant): `modello_embedding`, `dimensione`, `prefisso_documento`, `prefisso_domanda`. Se la collezione esiste con un modello, una dimensione o prefissi diversi dalla configurazione attuale, ingestion e ricerca si fermano: «La collezione ricette è stata creata con il modello X: per cambiare modello riesegui l'ingestion con --ricrea». `python -m rag.ingest --ricrea` elimina e ricrea la collezione (unico modo per cambiare modello).
- **Indici sul payload:** `capitolo` (keyword), `tipo` (keyword), `contiene_dosi` (bool, con la modifica A).

## 9. Ingestion — `python -m rag.ingest`

Script separato (non è uno strumento dell'agente), eseguito dall'host con il venv attivo. Passi, ciascuno con una riga di resoconto:
1. Lettura e controllo del corpus: `Corpus: 790 ricette, 13 introduzioni, 23 capitoli`.
2. Chunking: `Chunk: N (dimensione 1200, overlap 200)`.
3. Collegamento a Qdrant e controllo dei metadati (creazione della collezione e degli indici se manca).
4. Lettura delle `impronta` dei punti esistenti (scroll senza vettori).
5. Embedding solo dei chunk nuovi o con impronta diversa, a lotti; per i chunk con impronta uguale si aggiorna solo il payload se è cambiato (nessun vettore ricalcolato).
6. Upsert dei punti; eliminazione dei punti presenti nella collezione ma non più prodotti dal chunking (es. dopo un cambio di `CHUNK_SIZE`).
7. Resoconto: `Embedding calcolati: X, riusati: Y` e `Punti: prima P0, dopo P1 (aggiunti A, aggiornati U, rimossi R)`.

Una seconda esecuzione senza modifiche: 0 embedding calcolati, stesso numero di punti. Errori previsti (corpus mancante o non riconosciuto, Qdrant non raggiungibile con l'indicazione di `docker compose ps` e `QDRANT_URL`, LM Studio, modello cambiato) → messaggio chiaro, codice 1.

## 10. Ricerca — `rag/ricerca.py`

- Funzione riusabile (la userà il server MCP della lezione 8): `cerca(domanda, k=5, capitolo=None, solo_dosi=False)` → elenco ordinato di risultati con `rango`, `score`, `id_passaggio`, `tipo`, `numero`, `titolo`, `capitolo`, `posizione`, `n_chunk`, `testo`, `fonte`, più l'eventuale nota sulla riduzione di k.
- Regole: domanda obbligatoria e non vuota (dopo `strip`); `k` intero da 1 a `MAX_TOP_K = 10` (costante nel codice, tetto per la ricerca da terminale e la valutazione; il tool della lezione 8 avrà un tetto proprio, sez. 18): oltre il massimo viene ridotto a 10 e la riduzione è indicata nel risultato; k < 1 è un errore. Il filtro `capitolo` si confronta con i 23 nomi ignorando maiuscole e accenti; un valore sconosciuto è un errore con l'elenco dei valori validi. I filtri si applicano **durante** la ricerca (condizione `must` di Qdrant), quindi restituiscono k risultati se il capitolo ne contiene almeno k.
- Riga di comando: `python -m rag.ricerca "domanda" [--capitolo NOME] [--solo-dosi] [--k N]`. Per ogni risultato: rango, score (3 decimali), `id_passaggio`, numero e titolo (o titolo dell'introduzione), capitolo, `posizione+1/n_chunk`, testo (intero). Errori come nella sez. 9.

## 11. Valutazione — `python -m rag.valuta`

- Domande in `config/domande_rag.json` (modificabili senza toccare il codice): per ognuna `domanda`, `attese` (elenco di `documento_id`; vuoto = nessuna risposta nel corpus) e filtri facoltativi `capitolo`, `solo_dosi` (usati solo con `--filtri`). La fonte è trovata se un qualsiasi chunk di un documento atteso compare tra i primi k.
- Domande iniziali (fonte controllata leggendo il testo):

| # | Domanda | Fonte attesa | Origine |
|---|---|---|---|
| 1 | Quanta farina serve per 400 grammi di patate negli gnocchi? | ricetta-089 | slide 21 |
| 2 | Che vino si usa per il pollo alla cacciatora? | ricetta-208 | slide 21 |
| 3 | Come si chiama il cacciucco sulle coste dell'Adriatico? | ricetta-455, ricetta-456 | slide 21 |
| 4 | Quanti cappelletti bastano a un mangiatore moderato? | ricetta-007 | slide 22 |
| 5 | Perché gli gnocchi possono sciogliersi nell'acqua? | ricetta-089 | slide 22 |
| 6 | Che cosa si mette nel riso per farlo diventare giallo come a Milano? | ricetta-078, ricetta-079, ricetta-080 | propria |
| 7 | Come si fa crescere un panettone fatto in casa senza lievito di birra? | ricetta-604 | propria |
| 8 | Per un buon brodo la carne va messa in acqua fredda o già calda? | ricetta-001 | propria |
| 9 | In quale periodo dell'anno la sogliola è al meglio? | intro-piatti-di-pesce | propria (introduzione) |
| 10 | Qual è la ricetta del tiramisù? | nessuna | slide 21 |
| 11 | Come si cucina la paella valenciana? | nessuna | propria |

- Uscita: tabella Markdown con #, domanda, fonte attesa, posizione della prima fonte attesa (1…k o «assente»), score della fonte, score migliore, `id_passaggio` del primo risultato; poi un riepilogo: fonte trovata in X su Y domande con risposta, MRR, score migliore medio delle domande con risposta e di quelle senza. In testa la configurazione che l'ha prodotta (modello, collezione, numero di punti, dimensione e overlap, titolo nel testo sì/no, k, filtri sì/no), così ogni tabella si descrive da sola. Opzioni `--k N` (predefinito 5), `--filtri`, `--out FILE`. La ricerca è deterministica: a parità di indice la tabella si riproduce.

## 12. Modifica A — campo `contiene_dosi` e filtro

- `contiene_dosi = true` se il chunk contiene almeno una riga di un elenco delle dosi (sez. 4: elenco la cui prima riga ha rientro di 2 spazi). I versi non contano.
- Filtro `solo_dosi` in `cerca` e `--solo-dosi` nella riga di comando; si combina con `capitolo`; con il filtro tutti i risultati hanno il campo vero, al massimo k. Indice bool sul payload.
- I punti esistenti ricevono il campo **senza ricalcolare gli embedding**: il testo indicizzato non cambia, quindi l'impronta è uguale e l'ingestion aggiorna solo il payload (sez. 9, passo 5). Un test lo verifica contando le chiamate all'embedder.
- Valutazione dopo A: tabella con `--filtri` (le domande sulle dosi, 1 e 7, con `solo_dosi`) confrontata con quella di partenza.

## 13. Modifica B — titolo nel testo indicizzato

- `RAG_TITOLO_NEL_TESTO` (`true`/`false`): con `true` il testo inviato all'embedder è prefisso documento + `"{titolo} — {capitolo}\n\n{testo}"` (senza ` — {capitolo}` se il capitolo è nullo). Il payload `testo` resta quello originale: la ricerca restituisce il testo del chunk senza titolo.
- La valutazione di partenza e quella dopo A si fanno con `false`; dopo B il predefinito nel codice e nel `.env.example` diventa `true` (`false` resta per riprodurre le tabelle precedenti).
- Cambiando l'impostazione cambiano tutte le impronte: l'ingestion ricalcola tutti i chunk **senza ricreare la collezione** e i punti non aumentano. Un test verifica il testo passato all'embedder.
- Valutazione dopo B confrontata con quella dopo A; attesa da verificare: la ricetta 208 (la parola «cacciatora» è solo nel titolo) dovrebbe comparire.

## 14. Configurazione

Variabili nuove (lette da `rag/config.py`, stesso stile e stessi messaggi di `assistant/config.py`; documentate in `.env.example`): `EMBEDDING_MODEL` (obbligatoria), `QDRANT_URL`, `RAG_COLLECTION`, `CORPUS_FILE`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `EMBEDDING_BATCH`, `EMBEDDING_PREFIX_DOCUMENTO`, `EMBEDDING_PREFIX_DOMANDA`, `RAG_TITOLO_NEL_TESTO`. Riusate: `LMSTUDIO_BASE_URL`, `LMSTUDIO_TIMEOUT`. Gli script leggono il `.env` della radice come l'assistente.

## 15. Struttura dei file

- `rag/__init__.py`
- `rag/config.py` — configurazione e validazione.
- `rag/corpus.py` — lettura, delimitazione, capitoli, ricette, introduzioni, pulizia, controllo del corpus.
- `rag/chunking.py` — chunking e overlap (funzioni pure).
- `rag/embedder.py` — client degli embedding (LM Studio) con prefissi e lotti; interfaccia semplice sostituibile da un embedder finto nei test.
- `rag/index.py` — collezione Qdrant: creazione, metadati, indici, impronte, upsert, rimozione, ricerca con filtri.
- `rag/ingest.py` — script di ingestion (`python -m rag.ingest [--ricrea]`).
- `rag/ricerca.py` — `cerca` e riga di comando.
- `rag/valuta.py` — valutazione e tabella.
- `config/domande_rag.json` — domande con fonte attesa.
- `tests/test_rag_*.py` e `tests/data/artusi_estratto.txt` — estratto breve del file reale (pubblico dominio) con marcatori di Gutenberg, `RICETTE`, almeno due capitoli, un'introduzione, una ricetta con dosi e continuazioni, una lunga, una riga in maiuscolo interna, una riga «N.» fuori sequenza, `APPENDICE` e una parte dell'indice.

## 16. Test e verifiche

- **Automatici (senza LM Studio né Qdrant):** embedder finto deterministico (vettori da conteggio di parole con hash, dimensione piccola, registra i testi ricevuti) e `QdrantClient(":memory:")`. Casi: delimitazione del corpus e scarto di indice/appendice; ricette in sequenza e riga «N.» fuori sequenza come testo; capitoli e righe maiuscole interne; introduzioni e slug; ogni regola di pulizia; controllo del corpus (ricetta mancante, capitolo doppio); chunking (limite rispettato, documento corto = un chunk, paragrafi interi, riempimento a frasi, elenco diviso alle righe, frase lunghissima, overlap a frasi intere e vuoto, nessun chunk di solo overlap, determinismo); `id_passaggio` e ID stabili; due ingestion = stessi punti e 0 embedding la seconda volta; punti in eccesso rimossi dopo un cambio di dimensione; modello diverso bloccato e `--ricrea`; ricerca (domanda vuota, k ridotto con nota, k < 1, capitolo sconosciuto con elenco, filtro durante la ricerca: tutti i risultati del capitolo, filtro senza distinzione di maiuscole e accenti, testo originale restituito); `contiene_dosi` (dosi sì, versi no; filtro combinato; aggiornamento senza embedding); titolo nel testo (testo passato all'embedder, payload invariato, punti non aumentano); valutazione (posizione, assente, MRR, domande senza risposta, intestazione della configurazione); configurazione (valori mancanti o non validi). Suite completa prima del merge.
- **Ordine delle prove reali:** le evidenze di A e B dipendono dalla collezione costruita prima. La collezione di partenza va creata con il codice senza `contiene_dosi` e prima che esista il codice di A; quella di A prima del codice di B. Le tabelle si possono riprodurre dopo (senza `--filtri`, con `RAG_TITOLO_NEL_TESTO=false`), i conteggi delle ingestion no. Il piano mette quindi tre punti di prova reale bloccanti: dopo la pipeline di partenza, dopo A e dopo B. Li esegue Claude, perché sono comandi non interattivi con LM Studio e Qdrant accesi sull'host; i risultati vanno nel `docs/retrieval.md` e l'utente può ripeterli.
- **Prova reale (con LM Studio e Qdrant, attivata a mano):** `docker compose up -d qdrant`; `python -m rag.ingest` due volte (stesso numero di punti, 0 embedding la seconda); dashboard con la collezione; valutazione di partenza; modifica A (ingestion senza embedding ricalcolati, valutazione con filtri); modifica B (ingestion che ricalcola tutto senza aumentare i punti, valutazione); due query commentate (una con filtro per capitolo, una sul caso della ricetta 208). Una risposta simulata non vale come prova.

## 17. Documentazione

- `docs/retrieval.md`: scelte principali in breve; conteggi delle due ingestion; tabelle di partenza, dopo A e dopo B con il comando che le riproduce; due query commentate; casi migliorati e peggiorati.
- README: sezione RAG (copia del corpus in PowerShell, avvio di Qdrant, ingestion, ricerca, valutazione, diagnosi degli errori tipici della slide 23) con i soli comandi verificati.
- CLAUDE.md: pacchetto `rag/` nella struttura; regole stabili della slide 24 (ingestion come script separato, modello di embedding dalla configurazione, Qdrant con Docker Compose, dati scaricati fuori da Git); comandi; il RAG non è più «da non anticipare» (resta da non anticipare il workflow); `qdrant` come quinto servizio.

## 18. Scelte fatte da Claude

- Fonte trovata a livello di documento (un chunk qualsiasi della ricetta attesa), come nella tabella della slide 22.
- Impronta del testo indicizzato nel payload: unico meccanismo che soddisfa insieme la modifica A (nessun embedding ricalcolato) e la B (tutto ricalcolato senza ricreare la collezione).
- Prefissi `search_document:`/`search_query:` del modello nomic, configurabili e registrati nella collezione.
- `qdrant` è un servizio sempre avviato da `docker compose up` (cinque servizi): la lezione 8 lo farà usare all'agente in Docker. Cambia l'anti-obiettivo dello step 9 («nessun quinto container»), che va aggiornato nel README e nel CLAUDE.md.
- Ingestion e valutazione girano dall'host con il venv; niente container per l'ingestion.
- Immagine fissata a `qdrant/qdrant:v1.17.1`: quella scaricata ha il tag `latest` (con etichetta v1.17.1), quindi il primo `docker compose up` scarica una volta il tag fissato.
- Le prove reali dei tre punti bloccanti (sez. 16) le esegue Claude; l'utente le può ripetere.
- Domande proprie 6–9 e 11 scritte senza riprendere le parole del testo (es. «acqua fredda» contro «acqua diaccia», «periodo dell'anno» contro «d'inverno»).
- `MAX_TOP_K = 10` costante nel codice, non configurabile (slide 25: «massimo imposto dal codice»), predefinito 5. Il tetto dipende da chi legge i risultati: 10 vale per la ricerca da terminale e la valutazione, lette da una persona (una fonte in posizione 6–10 è un'informazione diagnostica). Per il tool `search_documents` della lezione 8, letto dal modello, ci sarà un tetto proprio più basso (probabilmente 5), da fissare nella spec della lezione 8 misurando il budget di contesto: `lfm2-24b` è caricato con 8192 token e k = 10 vale circa 2.300–3.400 token per ricerca.
- Lavoro su `feature/rag-ingestion` da `developer`; spec e piano su `developer` dopo l'approvazione.

## 19. Lasciato a chi costruisce

Nomi interni di funzioni e classi; formato esatto delle righe di resoconto (contenuto come sopra); scelta del `NAMESPACE` UUID; dimensione dei vettori dell'embedder finto; contenuto preciso dell'estratto di test, purché copra i casi della sez. 15.
