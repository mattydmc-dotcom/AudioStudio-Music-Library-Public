# AudioStudio Music Library

Anteprima indipendente del catalogo musicale desktop AudioStudio per Windows. Il progetto principale AudioStudio non fa parte di questo repository.

- Catalogo locale, importazione non distruttiva, cartelle monitorate.
- Playlist, raccolte, ricerca, metadati, player Qt e analisi audio.
- Revelation e Timeless includono tutti i brani contrassegnati, indipendentemente da BPM e valutazione.
- L'interfaccia è in italiano e mantiene il design Petrol & Amber.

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

## Stato della distribuzione
La CI pubblica verifica il sorgente e compila una preview di prova su Windows. Non pubblica ancora un binario scaricabile: l'inventario licenze e il pacchetto FFmpeg/FFprobe devono essere completati prima della distribuzione. La CI genera un inventario testuale dei pacchetti, degli avvisi disponibili e degli hash dei file congelati. Non costituisce autorizzazione alla distribuzione e non contiene il binario. Il repository non contiene materiale audio né copertine di terzi. Jost è fornito con la licenza OFL in `web_desktop/assets/OFL-Jost.txt`.

Il codice originale resta soggetto ai diritti del titolare; non è stata scelta una licenza di riutilizzo. Le dipendenze mantengono le proprie licenze.
