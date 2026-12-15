# Trasferimento offline a AudioStudio Mobile

In Music Library selezionare i brani desiderati (oppure nessuno per esportare l'intera libreria disponibile), cliccare **Esporta per Mobile** e salvare il file `.aslibrary`. Trasferirlo sull'iPhone e importarlo in **Impostazioni → Music Library** di AudioStudio Mobile.

L'esportazione non modifica gli audio originali, include i file, i metadati, le copertine JPEG in cache disponibili e l'appartenenza alle playlist. I file mancanti o con estensioni non supportate dal formato sono esclusi. La trasmissione è manuale e unidirezionale; non richiede server, cloud o credenziali.

Il formato ASLIB001 contiene: magic ASCII di 8 byte; payload audio e copertine non compressi; manifest UTF-8 JSON (versione 1, con offset assoluti); lunghezza manifest uint32 little-endian; magic finale. Nessun percorso assoluto del PC o token viene esportato.

Test: `python -m unittest music_library.test_mobile_package -v`.
