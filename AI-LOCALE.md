# Prova AI locale (facoltativa)

Non modifica il catalogo, non scarica immagini e non avvia ricerche web aggiuntive.

1. Scarica lo ZIP CPU Windows x64 del progetto [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/latest), non un installer né un pacchetto CUDA.
2. Nella cartella in cui si trova AudioStudioMusicLibrary.exe crea Engine/AI. Estrai tutti i file dello ZIP del motore direttamente in Engine/AI. Devono esserci llama-server.exe (oppure llama.exe con il comando serve) e le DLL dello stesso archivio.
3. Scarica il [modello ufficiale Qwen2.5-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/qwen2.5-1.5b-instruct-q4_k_m.gguf), circa 1,12 GB, nello stesso percorso e con il nome originale. Non rinominare. Il programma verifica lo SHA-256 ufficiale 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e prima dell'avvio.
4. In Ricerca web automatica, premi Prova AI locale (campione). Il campione Dutch Force riutilizza due risultati mostrati durante il collaudo; non necessita chiavi né connessione Internet. Per altri brani, apri Verifica e premi Prova AI locale dopo aver ottenuto i risultati.
5. Confronta le proposte e le evidenze. Questa prima versione non salva nulla; una pagina candidata alla copertina è soltanto un collegamento da verificare.

Il processo viene avviato soltanto per la prova, sulla CPU, su loopback 127.0.0.1 con chiave casuale e senza download del motore o del modello. Viene terminato a fine richiesta e si può interrompere. Non autorizzare accessi di rete pubblici; se il PC aziendale blocca il processo o la porta locale, fermarsi e rispettare le policy. Nessun componente AI binario viene incluso o redistribuito dal progetto. I componenti restano soggetti alle licenze upstream (llama.cpp MIT, modello Qwen Apache-2.0). I risultati web sono input non fidati: il programma convalida i riferimenti e le citazioni letterali, non certifica la loro correttezza semantica. Il test di efficacia e prestazioni richiede il modello reale sul PC. Il software principale funziona senza AI.
