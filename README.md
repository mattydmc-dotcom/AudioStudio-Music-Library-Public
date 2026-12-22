# AudioStudio Music Library

Anteprima indipendente del catalogo musicale desktop AudioStudio per Windows. Il progetto principale AudioStudio non fa parte di questo repository.

- Catalogo locale, importazione non distruttiva, cartelle monitorate.
- Playlist, raccolte, ricerca, metadati, player Qt e analisi audio.
- Revelation e Timeless includono tutti i brani contrassegnati, indipendentemente da BPM e valutazione.
- L'interfaccia è in italiano e mantiene il design Petrol & Amber.

## Preparazione portable personale (Windows 10/11 x64)

Scaricare il sorgente ZIP, estrarlo in una cartella scrivibile e avviare `Prepara-Portable.cmd`. La prima preparazione richiede Internet per scaricare Python da NuGet, i pacchetti da PyPI e il motore FFmpeg dal progetto upstream. Il preparatore individua un archivio datato Windows x64 LGPL condiviso dal repository upstream FFmpeg-Builds e, se necessario, usa la release latest con la stessa variante. Verifica sempre l'hash SHA-256 pubblicato e la configurazione dei motori. Non richiede installazione di sistema o privilegi amministrativi. Non aggira criteri aziendali di esecuzione o di rete: se il PC li blocca, interrompere la preparazione.

Il preparatore crea localmente `AudioStudioMusicLibrary/AudioStudioMusicLibrary.exe` e `AudioStudio-Music-Library-Portable.zip`, dopo i test di catalogo, avvio, estrazione e motori audio. L'applicazione è utilizzabile offline dopo la preparazione (i servizi di metadati online richiedono connessione). La cartella `.portable-build` contiene l'ambiente locale di compilazione; conservarla se si desidera il collaudo rapido, altrimenti può essere rimossa dopo il successo. Per preservare i dati, il preparatore non sovrascrive una cartella portable esistente.

Il workflow `Music Library personal portable builder` verifica questa procedura e carica esclusivamente un archivio sorgente con il preparatore. Non carica lo ZIP eseguibile generato sul runner; la revisione delle condizioni per la redistribuzione binaria resta aperta.

## Collaudo rapido (solo per uso personale)

Se hai già completato almeno una preparazione portable, non serve ripetere `Prepara-Portable.cmd` per ogni modifica al sorgente. Scarica ed estrai il nuovo ZIP, chiudi Music Library e avvia `Avvia-Collaudo.cmd` dalla nuova cartella. Inserisci il percorso della precedente cartella sorgente che contiene `.portable-build` e `AudioStudioMusicLibrary` (oppure il percorso della cartella del vecchio eseguibile). Il launcher usa il Python locale già scaricato, verifica le versioni esatte dei pacchetti, esegue il nuovo sorgente direttamente e riutilizza FFmpeg, FFprobe e l'eventuale `Engine/AI` del portable precedente. Non avvia pip, PyInstaller, download o compressioni.

Alla prima apertura crea una copia consistente del catalogo SQLite e della cache copertine nella cartella `Dati-Collaudo-Music-Library` accanto al portable precedente. Per i collaudi successivi usa sempre quella copia, indicando la medesima preparazione di riferimento. Le modifiche del collaudo non vengono trasferite automaticamente al catalogo stabile. Il titolo della finestra indica "Collaudo". Le credenziali Discogs eventualmente ricordate sono separate; le chiavi web restano in memoria. I file audio originali non vengono duplicati. Conserva la vecchia cartella portable **e** `.portable-build`; se Python o le dipendenze richieste cambiano, è necessaria una nuova preparazione completa. Questa modalità non genera un EXE e non sostituisce la verifica finale del pacchetto congelato.

## Sviluppo e verifica
Python 3.12 a 64 bit. Installare le dipendenze in un ambiente di sviluppo isolato:
```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s music_library -t . -v
$env:PYTHONPATH = (Get-Location).Path
python web_desktop/qt_desktop.py
```
Il programma può usare FFmpeg e FFprobe forniti dall'utente nella cartella `Engine` oppure presenti nel PATH. Non sono distribuiti qui. Sono necessari per analisi audio e waveform; catalogo, importazione e player Qt funzionano indipendentemente da questi eseguibili.

I token Discogs sono inseriti dall'utente a runtime, non inclusi nel sorgente. I dati della libreria e gli audio restano locali. La modalità portable usa il file `portable.flag` accanto all'eseguibile.

## Metadati locali
Il lettore TinyTag 2.1.2 (MIT) gestisce i tag e le copertine senza scrivere negli audio. I file AAC ADTS grezzi vengono letti mediante controllo dei frame, anche senza FFprobe; durata e frequenza sono quelle dichiarate dai frame (non una decodifica AAC completa). I campi assenti restano non valorizzati.

## Completamento automatico

All'avvio dell'app il lavoratore in background esamina i brani disponibili, inclusi quelli già catalogati e le nuove importazioni: cerca copertine locali mancanti e analizza BPM/tonalità mancanti con FFmpeg/FFprobe. I tag audio e le correzioni dell'utente hanno priorità. Non modifica i file audio. Gli esiti sono registrati nel catalogo per evitare di ripetere una ricerca ad ogni apertura; il comando Riprova dati mancanti azzera gli esiti.

Per abilitare la ricerca online, scegliere Completamento automatico > Attiva MusicBrainz. L'app invia artista e titolo al servizio, limita le richieste e completa solo album, etichetta e anno mancanti quando titolo, versione, artista, durata e release corrispondono senza ambiguità. Le altre corrispondenze restano da verificare. La scelta è memorizzata nel catalogo; si può disattivare MusicBrainz o mettere in pausa il completamento, che termina l'operazione locale già in corso. Discogs resta disponibile per il confronto manuale. Cover Art Archive può salvare localmente una miniatura della copertina frontale di una release identificata senza ambiguità tramite MusicBrainz, senza sostituire immagini esistenti. iTunes è una fonte facoltativa per release e anno. La ricerca web sperimentale può consultare SerpApi o Brave con una chiave personale, in memoria per la sessione: avvia un lotto di massimo 10 richieste (50 tentativi complessivi per sessione) dedicato ai brani con etichetta mancante, dà precedenza ai risultati di store musicali e propone le etichette esplicitamente riportate dai cataloghi musicali e dalle descrizioni dei relativi video. L'utente può confermarle o, abilitando l'opzione del lotto, salvare automaticamente la sola etichetta mancante quando una fonte di catalogo e una seconda fonte con artista, titolo e versione corrispondenti concordano, senza conflitti con la release nota. Le proposte discordanti o incerte richiedono verifica; i dati già presenti e i file audio non vengono modificati. Le proposte si basano sui risultati indicizzati, non sulla lettura diretta delle pagine. Un timeout isolato salta il brano e riprende dopo una breve attesa, due errori di rete consecutivi o un errore di credenziali/quota fermano il lotto. Non ripete richieste fallite automaticamente. Nessuna fonte online modifica BPM o tonalità.

## Analizza libreria

Il pulsante **Analizza** si trova nella Home, accanto alla ricerca. Un clic avvia il controllo dei soli dati mancanti: se uno o più brani sono selezionati analizza soltanto quelli; in assenza di selezione controlla l'intera libreria. La coda manuale ha priorità sul completamento in background e non include nuovi import. Un'operazione di background già in corso può terminare prima di passare alla selezione. I brani completi vengono ignorati, quelli non disponibili vengono conteggiati ma non elaborati. Non vengono modificati i file audio né sostituiti dati manuali. Il riepilogo consente pausa/ripresa, chiusura senza interrompere e verifica dei dati ancora mancanti. Il nuovo comando non richiede token e non avvia la ricerca AI a crediti; usa i motori locali, le fonti già abilitate e la successiva consultazione visiva sperimentale descritta qui sotto. Le impostazioni e i comandi precedenti di ricerca web rimangono disponibili per verifiche specifiche.

### Consultazione visiva sperimentale (ramo di sviluppo)

Terminato il controllo locale avviato da **Analizza**, la preview consulta fino a 5 brani incompleti su Beatport tramite il processo Qt indipendente già collaudato. Elektrobeats non viene più interrogato automaticamente in questa fase. Invia soltanto artista e titolo, apre la ricerca pubblica in una finestra Qt separata e temporanea, segue il primo link release visibile e, esclusivamente in caso di identità discordante, fino a due altre release distinte, delimita la scheda e acquisisce uno screenshot. I dati sono letti con OCR offline; la copertina proviene esclusivamente dai pixel della schermata. Il browser usa il normale rendering web, navigazione principale limitata a ricerca e release Beatport, profilo temporaneo, download annullati e protezioni standard attive; non legge risposte di rete o testo HTML né chiama direttamente API del sito. Non ripete richieste fallite e non aggira blocchi. La chiusura del browser interrompe la consultazione. Il processo figlio non accede al catalogo: restituisce una proposta attraverso file temporanei eliminati a fine consultazione, e la libreria conserva la conferma esplicita già esistente. L'automazione resta soggetta alla disponibilità e alle condizioni del sito e non è stata autorizzata alla distribuzione generalizzata.

Il motore OCR cerca Tesseract già disponibile nel PATH oppure in `Engine/OCR/tesseract.exe` (non incluso né scaricato automaticamente). In Windows, in assenza di Tesseract, tenta Windows.Media.Ocr tramite PowerShell di sistema e le lingue già disponibili, senza modificare policy o installare componenti. Se non funziona, segnala il blocco e lascia i campi immutati. Il processo indipendente e l'OCR Windows sono stati collaudati sul brano Different Places; il nuovo collegamento al catalogo deve essere collaudato nella preview.

La preview propone soltanto schede Single che corrispondono all'artista e al titolo; le varianti Original/Extended non indicate nella scheda sono segnalate come da verificare. Remix discordanti, compilation o campi incompatibili sono respinti. Nessun campo o copertina viene salvato prima della conferma esplicita, e non vengono sovrascritti dati esistenti. Beatport apre fino a tre schede release visibili dalla ricerca pubblica (solo se l'identità delle precedenti non coincide), legge etichetta e anno dallo screenshot dell'intestazione e ritaglia la copertina; richiede una corrispondenza artista/titolo e segnala sempre il mix come non verificato. Il percorso indipendente e l'integrazione sono stati collaudati sul PC reale; alcune altre release non corrispondono e la nuova diagnostica mostra il testo OCR e il motivo del rifiuto. Sono supportati anche i percorsi localizzati come /it/release/... e viene mostrata la diagnostica Qt in caso di mancato caricamento. Se la fonte non si carica o non trova una corrispondenza certa, l'unica alternativa contestuale è Leggi screenshot Beatport: incolla il link pubblico della release, ritaglia con Win+Maiusc+S l'intestazione dalla copertina quadrata fino al testo a destra, senza bordi, e premi Leggi screenshot. Solo in seguito a questo clic vengono letti i pixel negli appunti; nessuna cattura automatica del desktop, nessun accesso al sito nel fallback. I dati sono sottoposti allo stesso controllo identità e conferma. La diagnostica dello screenshot mostra il testo OCR in caso di errore, senza salvarlo o inviarlo online; le intestazioni separate su più righe sono riconosciute e non è necessario rileggere una data già presente per proporre un'etichetta mancante. L'avvio della consultazione viene accodato al ciclo eventi Qt per non trattenere la chiamata del canale grafico. Le vecchie impostazioni avanzate sono raggruppate e chiuse per impostazione predefinita.

Il modulo isolato `music_library.visual_probe` rimane disponibile per provare manualmente gli screenshot con Tesseract (`python -m music_library.visual_probe --help`). Il test Qt usa una scheda sintetica offline; non contiene copertine di terzi e non consulta siti reali. Il workflow dedicato al ramo sperimentale verifica catalogo, contratto API e screenshot Qt senza generare un nuovo portable.

### Prova navigazione indipendente (diagnostica)

`Prova-Navigazione.cmd` riutilizza il Python già preparato e avvia un processo Qt separato, senza aprire Music Library o il suo database. Il campione fisso è Different Places — Nitrous Oxide e TJAM. Il processo diagnostico usa il normale rendering web in un profilo temporaneo senza il precedente filtro applicativo delle sole risorse statiche; le navigazioni principali restano limitate a ricerca e release Beatport, i download sono annullati e le protezioni standard del browser rimangono attive. Nessuna lettura delle risposte di rete o chiamata diretta agli endpoint del sito. La prova cerca su Beatport, segue il primo link release visibile, ritaglia intestazione/copertina dello screenshot e verifica l'identità della scheda con l'OCR locale. Se manca la data o l'etichetta, prova una sola seconda lettura del pannello superiore dello stesso screenshot, senza modificare il lettore manuale. Si ferma in caso di navigazione fallita o riconoscimento non confermato: non aggira blocchi, non ripete richieste, non modifica impostazioni di rete o sicurezza. Una cartella locale `Prova-Navigazione-*` contiene la diagnostica temporale, le trascrizioni OCR e, se acquisiti, i ritagli e il risultato OCR; nessun upload. Il controllo automatico CI usa una scheda sintetica offline, non costituisce un collaudo di accesso a Beatport.

## AI locale e schede catalogo verificate

La prova AI è in sola lettura; in **Cerca e analizza con AI** si può invece autorizzare il completamento dei soli dati mancanti. Una scheda strutturata di MusicBrainz o Discogs può bastare quando artista, titolo, mix, durata e release corrispondono senza ambiguità; i risultati discordanti rimangono da confermare. Discogs usa esclusivamente l’API con il token già configurato; il recupero delle copertine personali usa la release verificata e la sua immagine primaria o Cover Art Archive. Non sostituisce le copertine presenti, non redistribuisce opere e non modifica i file audio. Le altre proposte AI richiedono le precedenti regole di concordanza; Beatport resta un collegamento consultabile, non una fonte automatica o un input del modello. Non vengono aggiunte chiamate dirette a Beatport. La copertura dei cataloghi e la disponibilità delle immagini non sono garantite. Per preparare il modello, consulta [AI-LOCALE.md](AI-LOCALE.md). BPM e tonalità restano interni. Il pacchetto principale non contiene il motore o il modello AI.

## Stato della distribuzione
La CI pubblica verifica il sorgente, compila una preview Windows x64, prepara uno ZIP portable sul runner e ne verifica l'avvio dopo l'estrazione, oltre a FFmpeg e FFprobe. **Lo ZIP eseguibile non viene caricato come artifact pubblico.**

L'artifact `music-library-distribution-audit`, disponibile nella sezione Actions del workflow, contiene esclusivamente evidenze testuali:

- `portable-candidate.json`: esito dei test di estrazione, avvio e motori audio; dimensione e hash dello ZIP temporaneo.
- `runtime-manifest.json`: inventario e hash dei file congelati.
- `native-components.json`: versioni PE, import diretti e ritardati e classificazione indicativa.
- `native-provenance.json`: confronto con i binari installati nell'ambiente CI, corrispondenze esatte e componenti ancora da attribuire.
- `packages.json`, `notices/`, `licenses/`, `ffmpeg/`, `SOURCE-REFERENCES.md`: versioni, avvisi, testi e riferimenti per la revisione.

La build è tecnicamente collaudabile, ma la revisione della distribuzione resta aperta (`NOT CLEARED`). Una corrispondenza SHA-256 non dimostra da sola la disponibilità del sorgente corrispondente né la completezza degli avvisi. Sono ancora da verificare i componenti non attribuiti, i due insiemi FFmpeg distinti, Qt WebEngine/Chromium e le relative evidenze di distribuzione. Non sono pubblicate release binarie.

Il repository non contiene materiale audio né copertine di terzi. Jost è fornito con la licenza OFL in `web_desktop/assets/OFL-Jost.txt`.

Il codice originale resta soggetto ai diritti del titolare; non è stata scelta una licenza di riutilizzo. Le dipendenze mantengono le proprie licenze.
