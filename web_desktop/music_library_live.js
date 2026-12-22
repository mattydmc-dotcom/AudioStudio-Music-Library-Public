/* Native mode only; standalone design reference remains unchanged. */
function prepareMusicLibrary() {
    // Drop the standalone mock data before the asynchronous native bridge starts.
    const el = id => document.getElementById(id);
    for (const id of ["rows", "covers", "detail", "wave"]) el(id).replaceChildren();
    for (const id of ["title", "artist"]) el(id).textContent = "";
    el("thumb").removeAttribute("src");
    el("count").textContent = "Caricamento catalogo…";
    el("search").oninput = null;
    const time = document.querySelector("footer > small");
    if (time) time.textContent = "–:– / –:–";
    document.querySelectorAll("[data-mode]").forEach(b => { b.onclick = null; });
    for (const id of ["nav", "lists", "folders"]) {
        el(id).querySelectorAll("button").forEach((button, index) => {
            button.onclick = null;
            button.querySelector("small")?.replaceChildren();
            if (id === "nav" && (index === 0 || index === 3)) {
                button.onclick = () => {
                    el("nav").querySelectorAll("button").forEach(b => b.classList.toggle("active", b === button));
                };
            } else {
                button.disabled = true;
                button.title = "Non ancora disponibile";
            }
        });
    }
    for (const id of ["shuffle", "prev", "play", "next", "repeat"]) {
        const button = el(id);
        if (button) {
            button.onclick = null;
            button.disabled = true;
        }
    }
}

function startMusicLibrary() {
    if (window.__musicLibraryStarted) return;
    window.__musicLibraryStarted = true;
    const api = window.pywebview.api;
    let generation = 0, selected = null, sort = "artist", descending = false, filters = {}, offset = 0, total = 0, sectionFilters = {}, sidebarSection = null;
    const pageSize = 100;
    let visibleTracks=[], queue=[], queueIndex=-1, repeat=false, advancing=false, endedHandled=false, queueContext=null, visibleContext=null, queueOffset=0, queueTotal=0;
    const selection = new Set();
    let selectionAnchor = null;
    const el = id => document.getElementById(id);
    const cell = (row, value) => {
        const td = document.createElement("td");
        td.textContent = value ?? "—";
        row.append(td);
    };
    function clearResults() {
        for (const id of ["covers", "rows", "detail"]) el(id).replaceChildren();
        selected = null;
        visibleTracks=[];
        selection.clear(); selectionAnchor=null;
    }
    function setMode(mode) {
        document.body.className = mode;
        document.querySelectorAll("[data-mode]").forEach(b => b.classList.toggle("active", b.dataset.mode === mode));
    }
    function displayBpm(value) {
        return Number.isFinite(value)&&value>0?Math.round(value):null;
    }
    function preciseBpmTitle(value) {
        return displayBpm(value)===null?"":"BPM preciso: "+String(value).replace(".",",");
    }
    function readBpm(text) {
        const input = text.trim();
        if (!input) return null;
        const bpm = /^\d+(?:[.,]\d+)?$/.test(input) ? Number(input.replace(",", ".")) : NaN;
        if (!Number.isFinite(bpm) || bpm <= 0) {
            throw new Error("BPM non valido: inserisci un numero positivo (es. 128,5).");
        }
        return bpm;
    }
    async function refresh(reselect = null) {
        const request = ++generation;
        const query = el("search").value;
        const activeFilters = {...filters,...sectionFilters};
        document.querySelectorAll("[data-rating-playlist]").forEach(b=>b.classList.toggle("active",sectionFilters.rating!==undefined&&Number(b.dataset.ratingPlaylist)===sectionFilters.rating));
        try {
            if (sidebarSection) {
                const section = sidebarSection;
                const result = await api.library_groups(section, query, pageSize, offset, activeFilters);
                if (request !== generation) return;
                total = result.total;
                clearResults();
                const fields = section === "release" ? ["artist", "album"] : [section];
                for (const item of result.items) {
                    const tr = document.createElement("tr");
                    cell(tr, fields.map(f => item[f] || (f === "album" ? "Senza release" : "—")).join(" — "));
                    cell(tr, item.track_count + " tracce");
                    tr.onclick = () => {
                        sidebarSection = null;
                        sectionFilters = Object.fromEntries(fields.map(f => [f, item[f]]));
                        offset = 0;
                        refresh();
                    };
                    el("rows").append(tr);
                }
                el("count").textContent = total + " gruppi · " + result.items.length + " visualizzati";
                return;
            }
            if(document.body.classList.contains("immersive")){
                const groups=await api.library_groups("release",query,pageSize,offset,activeFilters);
                if(request!==generation)return;
                total=groups.total;
                clearResults();
                for(const group of groups.items){
                    const album=document.createElement("div");album.className="album";
                    const image=document.createElement("img");image.className="cover";image.alt="";
                    const name=document.createElement("b");name.textContent=group.album||"Senza release";
                    const artist=document.createElement("small");artist.textContent=group.artist+" · "+group.track_count+" tracce";
                    album.append(image,name,artist);el("covers").append(album);
                    api.library_artwork(group.representative_id).then(src=>{if(request===generation && src?.startsWith("data:image/jpeg;base64,"))image.src=src;}).catch(()=>{});
                    album.onclick=()=>{sectionFilters={artist:group.artist,album:group.album};offset=0;document.querySelector('[data-mode="hybrid"]').click();};
                }
                el("count").textContent=groups.total+" release · "+groups.items.length+" visualizzate";
                return;
            }
            const result = await api.library_tracks(query, activeFilters, sort, descending, pageSize, offset);
            if (request !== generation) return;
            total=result.total;
            clearResults();
            visibleTracks=result.items.slice();
            visibleContext={query,filters:activeFilters,sort,descending,offset,total:result.total};
            const releases = new Set();
            let rowToReselect = null;
            for (const [i, track] of result.items.entries()) {
                const tr = document.createElement("tr");
                for (const value of [offset+i+1,track.title,track.artist,track.album,track.label,track.genre,displayBpm(track.bpm),track.musical_key,track.favorite?"♥":"♡","★".repeat(track.rating||0),track.year]) cell(tr,value);
                tr.children[6].title=preciseBpmTitle(track.bpm);
                const titleCell = tr.children[1];
                const titleWrap = document.createElement("div");
                titleWrap.className = "trackcell";
                const miniature = document.createElement("img");
                miniature.alt = "";
                const titleText = document.createElement("span");
                titleText.textContent = track.title;
                titleWrap.append(miniature,titleText);
                titleCell.replaceChildren(titleWrap);
                const album = document.createElement("div");
                album.className = "album";
                const cover = document.createElement("img");
                cover.className = "cover";
                cover.alt = "";
                const name = document.createElement("b");
                name.textContent = track.album || track.title;
                const artist = document.createElement("small");
                artist.textContent = track.artist;
                album.append(cover,name,artist);
                const releaseKey=JSON.stringify([track.artist,track.album||track.id]);
                if (!releases.has(releaseKey) && (releases.size < 7 || document.body.classList.contains("immersive"))) {el("covers").append(album);releases.add(releaseKey);}
                if(track.cover) api.library_artwork(track.id).then(src=>{
                    if(request!==generation || !src || !src.startsWith("data:image/jpeg;base64,")) return;
                    miniature.src=src; cover.src=src;
                }).catch(()=>{});
                album.onclick=()=>tr.click();
                tr.oncontextmenu = event => {
                    event.preventDefault();
                    if(!selection.has(track.id)){selection.clear();selection.add(track.id);selectionAnchor=i;}
                    const ids=[...selection];
                    const dialog=document.createElement("dialog");
                    dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:16px";
                    const heading=document.createElement("p");heading.textContent=ids.length+" brani selezionati";dialog.append(heading);
                    for(const tag of ["revelation","timeless"])for(const enabled of [true,false]){
                        const button=document.createElement("button");
                        button.textContent=(enabled?"Assegna ":"Rimuovi ")+(tag==="revelation"?"Revelation":"Timeless");
                        button.onclick=async()=>{dialog.close();try{await api.library_set_tag(ids,tag,enabled);await refresh(track.id);}catch(e){el("count").textContent=e.message;}};
                        dialog.append(button,document.createElement("br"));
                    }
                    const personal=document.createElement("div");
                    const addCommand=(label,changes)=>{
                        const button=document.createElement("button");button.textContent=label;
                        button.onclick=async()=>{dialog.close();try{await api.library_update_metadata(ids,changes);await refresh(track.id);}catch(e){el("count").textContent=e.message;}};
                        personal.append(button);
                    };
                    addCommand("Aggiungi ai preferiti",{favorite:true});
                    addCommand("Rimuovi dai preferiti",{favorite:false});
                    const ratingLabel=document.createElement("p");ratingLabel.textContent="Valutazione";personal.append(ratingLabel);
                    for(let rating=0;rating<=5;rating++)addCommand(rating===0?"Azzera":"★".repeat(rating),{rating});
                    dialog.append(personal);
                    const edit=document.createElement("button");edit.textContent="Modifica metadati…";
                    edit.onclick=()=>{dialog.close();editTrackMetadata(ids,track);};dialog.append(edit);
                    const close=document.createElement("button");close.textContent="Annulla";close.onclick=()=>dialog.close();dialog.append(close);
                    dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
                };
                tr.onclick = async (event) => {
                    if(event?.shiftKey && selectionAnchor!==null){
                        const lo=Math.min(selectionAnchor,i),hi=Math.max(selectionAnchor,i);
                        for(let j=lo;j<=hi;j++)selection.add(result.items[j].id);
                    }else if(event?.ctrlKey||event?.metaKey){
                        if(selection.has(track.id))selection.delete(track.id);else selection.add(track.id);
                        selectionAnchor=i;
                    }else{selection.clear();selection.add(track.id);selectionAnchor=i;}
                    selected = track.id;
                    let detail;
                    try { detail = await api.library_select(track.id); }
                    catch(error) { if(request===generation && selected===track.id) el("count").textContent=error.message; return; }
                    if (request !== generation || selected !== track.id || !detail) return;
                    el("rows").querySelectorAll("tr").forEach((r,j)=>{const active=selection.has(result.items[j].id);r.classList.toggle("selected",active);r.setAttribute("aria-selected",String(active));});
                    el("detail").replaceChildren();
                    const summary=document.createElement("div");summary.className="summary";
                    const image=document.createElement("img");image.className="cover";image.alt="";
                    if(cover.hasAttribute("src")) image.src=cover.src;
                    else if(detail.cover) api.library_artwork(track.id).then(src=>{
                        if(request===generation && selected===track.id && src?.startsWith("data:image/jpeg;base64,")){image.src=src;}
                    }).catch(()=>{});
                    const info=document.createElement("div");
                    const heading=document.createElement("h3");heading.textContent=detail.album||detail.title;info.append(heading);
                    for(const value of [detail.artist,"Release: "+(detail.album||"—"),"Etichetta: "+(detail.label||"—"),"Anno: "+(detail.year??"—"),"Genere: "+(detail.genre||"—")]){
                        const p=document.createElement("p");p.textContent=value;info.append(p);
                    }
                    summary.append(image,info);el("detail").append(summary);
                    const actions=document.createElement("div");actions.className="actions";
                    for(const label of ["Riproduci","♡","☷","•••"]){const button=document.createElement("button");button.textContent=label;button.disabled=true;actions.append(button);}
                    actions.firstChild.className="gold";actions.firstChild.disabled=false;actions.firstChild.onclick=()=>playTrack(detail);el("detail").append(actions);
                    const savePersonal=async changes=>{try{await api.library_update_metadata([track.id],changes);await refresh(track.id);}catch(e){el("count").textContent=e.message;}};
                    const heart=actions.children[1];heart.disabled=false;heart.textContent=detail.favorite?"♥":"♡";heart.onclick=()=>savePersonal({favorite:!detail.favorite});
                    const seconds=Number.isFinite(detail.duration)?Math.floor(detail.duration):null;
                    const duration=seconds===null?"—":Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
                    for (const [label,value] of [["BPM",displayBpm(detail.bpm)],["Tonalità",detail.musical_key],["Durata",duration],["Formato",detail.format],["Dimensione",null],["Valutazione","★".repeat(detail.rating||0)+"☆".repeat(5-(detail.rating||0))],["Tag",null]]) {
                        const line=document.createElement("div");line.className="detailrow";
                        if(label==="Valutazione"){
                            const caption=document.createElement("span");caption.textContent=label;line.append(caption);
                            const stars=document.createElement("span");
                            for(let rating=1;rating<=5;rating++){
                                const star=document.createElement("button");star.textContent=rating<=detail.rating?"★":"☆";star.title=rating+" stelle";star.setAttribute("aria-label",star.title);
                                star.style.cssText="background:transparent;border:0;color:inherit;padding:0;cursor:pointer";
                                star.onclick=()=>savePersonal({rating:rating===detail.rating?0:rating});stars.append(star);
                            }
                            line.append(stars);el("detail").append(line);continue;
                        }
                        if(label==="Tag"){
                            const caption=document.createElement("span");caption.textContent=label;line.append(caption);
                            const controls=document.createElement("span");
                            for(const tag of ["revelation","timeless"]){
                                const lab=document.createElement("label"),check=document.createElement("input");check.type="checkbox";check.checked=Boolean(track[tag]);
                                lab.append(check,document.createTextNode(tag==="revelation"?"Revelation":"Timeless"));controls.append(lab);
                                check.onchange=async()=>{check.disabled=true;try{await api.library_set_tag([track.id],tag,check.checked);await refresh(track.id);}catch(e){check.checked=!check.checked;el("count").textContent=e.message;}finally{check.disabled=false;}};
                            }
                            line.append(controls);el("detail").append(line);continue;
                        }
                        for(const text of [label,value??"—"]){const span=document.createElement("span");span.textContent=text;line.append(span);}
                        if(label==="BPM")line.lastElementChild.title=preciseBpmTitle(detail.bpm);
                        el("detail").append(line);
                    }
                    const more=actions.lastElementChild;
                    more.disabled=false;more.title="Comandi analisi";
                    more.onclick=()=>{
                        const old=el("detail").querySelector("[data-analysis-menu]");
                        if(old){old.remove();more.setAttribute("aria-expanded","false");return;}
                        const menu=document.createElement("div");menu.dataset.analysisMenu="";menu.className="actions";
                        menu.style.flexWrap="wrap";
                        more.setAttribute("aria-expanded","true");
                        const command=(label,fn,disabled=false)=>{
                            const button=document.createElement("button");button.textContent=label;button.disabled=disabled;
                            button.onclick=async()=>{menu.remove();more.setAttribute("aria-expanded","false");try{await fn();}catch(e){el("count").textContent=e.message;}};
                            menu.append(button);
                        };
                        const correct = async changes => {
                            await api.library_correct(track.id, changes);
                            if (request === generation) await refresh(selected);
                        };
                        command("Cerca metadati su Discogs",()=>discogsLookup(track.id));
                        command("Ricerca metadati sul web",()=>webLookup(track.id));
                        command("Cerca su Beatport",()=>api.library_web_search(track.id,"beatport"));
                        command("Cerca su Traxsource",()=>api.library_web_search(track.id,"traxsource"));
                        command("Ripristina metadati online",()=>discogsReset(track.id));
                        command("Modifica metadati…",()=>editTrackMetadata(selection.has(track.id)?[...selection]:[track.id],track));
                        command("Analizza brano",()=>libraryScanDialog([track.id]));
                        const audioIds=selection.has(track.id)&&selection.size>1?[...selection]:[track.id];
                        command("Ricalcola BPM e tonalità"+(audioIds.length>1?" ("+audioIds.length+")":""),()=>audioAnalysisDialog(audioIds),!track.available);
                        command("Analizza selezione ("+selection.size+")",()=>libraryScanDialog([...selection]),selection.size<2);
                        for(const [field,label,value] of [["bpm","BPM",detail.bpm],["camelot","Camelot",detail.musical_key]]){
                            command("Correggi "+label,async()=>{
                                const input=window.prompt(label+" (vuoto per ripristinare)",value??"");
                                if (input === null) return;
                                const parsed = field === "bpm" ? readBpm(input) : (input.trim().toUpperCase() || null);
                                await correct({[field]: parsed});
                            });
                        }
                        for(const factor of [.5,2]){
                            const bpm=detail.bpm*factor;
                            command(factor===.5?"BPM ÷2":"BPM ×2",()=>correct({bpm}),!Number.isFinite(detail.bpm)||!Number.isFinite(bpm)||bpm<=0);
                        }
                        command("Ripristina valori automatici",()=>correct({bpm:null,camelot:null}));
                        actions.after(menu);
                    };
                    const notesLabel=document.createElement("p");notesLabel.className="notes-label";notesLabel.textContent="Note";
                    const notes=document.createElement("textarea");notes.value=detail.notes||"";notes.maxLength=65536;
                    notes.onchange=async()=>{try{await api.library_update_metadata([track.id],{notes:notes.value});}catch(e){el("count").textContent=e.message;}};
                    el("detail").append(notesLabel,notes);
                };
                tr.ondblclick=()=>playTrack(track);
                el("rows").append(tr);
                if (track.id === reselect) rowToReselect = tr;
            }
            el("count").textContent = result.total + " tracce · " + result.items.length + " visualizzate";
            rowToReselect?.click();
        } catch(error) {
            if(request===generation) el("count").textContent = "Errore catalogo: "+error.message;
        }
    }
    let shuffle=false, shuffleReady=false;
    let playbackId=null, playbackSerial=0, playbackBusy=false;
    const timeLabel=document.querySelector("footer > small");
    const volume=document.querySelector('footer input[type="range"]');
    const formatTime=ms=>Math.floor(ms/60000)+":"+String(Math.floor(ms/1000)%60).padStart(2,"0");
    const wave=el("wave");
    let playbackDuration=0, seekable=false, dragging=false;
    function drawWave(peaks){
        wave.replaceChildren();
        const ns="http://www.w3.org/2000/svg";
        const values=Array.isArray(peaks)?peaks.slice(0,500):[];
        const path=document.createElementNS(ns,"path");
        path.setAttribute("d",values.length?values.map((v,i)=>{const x=(i+.5)*460/values.length;const h=Math.max(1,Math.min(1,Math.max(0,Number(v)||0))*37);return "M"+x+" "+(40-h)+"V"+(40+h);}).join(" "):"M0 40H460");
        path.setAttribute("stroke","#49666a");path.setAttribute("stroke-width",String(values.length?Math.min(2,320/values.length):2));path.setAttribute("fill","none");
        const defs=document.createElementNS(ns,"defs"),clip=document.createElementNS(ns,"clipPath"),rect=document.createElementNS(ns,"rect");
        clip.id="library-played-clip";rect.id="library-played-width";rect.setAttribute("width","0");rect.setAttribute("height","80");clip.append(rect);defs.append(clip);
        const played=path.cloneNode();played.setAttribute("stroke","#D4AA70");played.setAttribute("clip-path","url(#library-played-clip)");
        wave.append(defs,path,played);
    }
    function progress(fraction){el("library-played-width")?.setAttribute("width",String(460*Math.max(0,Math.min(1,fraction))));}
    function pointerFraction(e){const bounds=wave.getBoundingClientRect();return Math.max(0,Math.min(1,(e.clientX-bounds.left)/Math.max(1,bounds.width)));}
    wave.onpointerdown=e=>{if(!seekable||!playbackDuration||e.button!==0)return;dragging=true;wave.setPointerCapture(e.pointerId);progress(pointerFraction(e));};
    wave.onpointermove=e=>{if(dragging)progress(pointerFraction(e));};
    wave.onpointercancel=()=>{dragging=false;};
    wave.onpointerup=async e=>{if(!dragging)return;dragging=false;try{renderPlayback(await api.library_playback_seek(Math.round(pointerFraction(e)*playbackDuration)));}catch(error){el("count").textContent=error.message;}};
    function renderPlayback(state){
        if(!state)return;
        playbackDuration=state.duration;seekable=state.seekable;
        if(!dragging)progress(state.duration?state.position/state.duration:0);
        el("play").textContent=state.playing||state.pending?"Ⅱ":"▶";
        el("play").disabled=!state.track_id;
        if(timeLabel)timeLabel.textContent=formatTime(state.position)+" / "+formatTime(state.duration);
        if(state.error)el("play").title=state.error;else el("play").title="Riproduci / Pausa";
    }
    async function playManualQueue(tracks,start){
        const playable=tracks.slice(start).filter(t=>t.available);
        if(!playable.length)throw Error("Nessun brano disponibile");
        const prefix=tracks.slice(0,start).filter(t=>t.available);
        const snapshot=[...prefix,...playable];
        await playTrack(playable[0]);
        if(playbackId!==playable[0].id)return;
        queue=snapshot;queueContext=null;queueOffset=0;queueTotal=snapshot.length;queueIndex=prefix.length;
        shuffleReady=false;
        if(shuffle){await api.library_shuffle_start(queueTotal,queueIndex);shuffleReady=true;}
        updateQueueControls();
    }
    async function playTrack(track, keepQueue=false){
        const serial=++playbackSerial;
        playbackBusy=true;
        try{
            const state=await api.library_play(track.id);
            if(serial!==playbackSerial)return;
            playbackId=track.id;
            endedHandled=false;
            if(!keepQueue){queue=visibleTracks.slice();queueContext=visibleContext?{...visibleContext}:null;queueOffset=queueContext?.offset??0;queueTotal=queueContext?.total??queue.length;if(!queue.some(t=>t.id===track.id)){queue=[track];queueContext=null;queueOffset=0;queueTotal=1;}queueIndex=queue.findIndex(t=>t.id===track.id);}
            if(!keepQueue){shuffleReady=false;if(shuffle){await api.library_shuffle_start(queueTotal,queueOffset+queueIndex);shuffleReady=true;}}
            updateQueueControls();
            el("title").textContent=track.title;el("artist").textContent=track.artist;
            el("thumb").removeAttribute("src");drawWave([]);
            api.library_playback_waveform(track.id).then(peaks=>{if(serial===playbackSerial)drawWave(peaks);}).catch(()=>{});
            renderPlayback(state);
            api.library_artwork(track.id).then(src=>{if(serial===playbackSerial&&(src?.startsWith("data:image/jpeg;base64,")||(track.id.startsWith("episode:")&&src?.startsWith("data:image/png;base64,"))))el("thumb").src=src;}).catch(()=>{});
        }catch(e){if(serial===playbackSerial)el("count").textContent=e.message;}
        finally{if(serial===playbackSerial)playbackBusy=false;}
    }
    function updateQueueControls(){
        const absolute=queueOffset+queueIndex;
        el("prev").disabled=queueIndex<0||(!shuffle&&absolute<=0);
        el("next").disabled=queueIndex<0||(!shuffle&&absolute>=queueTotal-1&&!repeat);
    }
    async function advance(direction){
        if(advancing||playbackBusy||queueIndex<0)return;
        let absolute=queueOffset+queueIndex+direction;
        if(!shuffle){if(absolute>=queueTotal&&repeat)absolute=0;if(absolute<0||absolute>=queueTotal)return;}
        advancing=true;
        const serial=playbackSerial;
        try{
            if(shuffle){if(!shuffleReady){await api.library_shuffle_start(queueTotal,queueOffset+queueIndex);shuffleReady=true;}absolute=await api.library_shuffle_step(direction,repeat);if(absolute===null||serial!==playbackSerial)return;}
            let items=queue, start=queueOffset;
            if(absolute<start||absolute>=start+items.length){
                if(!queueContext)return;
                start=Math.floor(absolute/pageSize)*pageSize;
                const c=queueContext;
                const result=await api.library_tracks(c.query,c.filters,c.sort,c.descending,pageSize,start);
                if(serial!==playbackSerial)return;
                items=result.items;
            }
            const target=items[absolute-start];
            if(!target)return;
            await playTrack(target,true);
            if(playbackSerial===serial+1&&playbackId===target.id){queue=items;queueOffset=start;queueIndex=absolute-start;updateQueueControls();}
        }catch(e){el("count").textContent=e.message;}
        finally{advancing=false;}
    }
    // The approved footer has no separate shuffle button; expose it through
    // the existing repeat control's context menu until visual approval.
    const shuffleToggle=async()=>{
        if(advancing||playbackBusy)return;
        shuffle=!shuffle;shuffleReady=false;
        if(shuffle&&queueIndex>=0){try{await api.library_shuffle_start(queueTotal,queueOffset+queueIndex);shuffleReady=true;}catch(e){shuffle=false;el("count").textContent=e.message;}}
        updateQueueControls();
        if(repeatControl)repeatControl.title="Ripeti coda · Shuffle "+(shuffle?"attivo":"disattivo")+" (clic destro)";
    };
    el("prev").onclick=()=>advance(-1);
    el("next").onclick=()=>advance(1);
    const repeatControl=[...document.querySelectorAll("footer > span")].find(x=>x.textContent.trim()==="↻");
    if(repeatControl){
        repeatControl.setAttribute("role","button");repeatControl.tabIndex=0;
        repeatControl.setAttribute("aria-pressed","false");repeatControl.title="Ripeti coda";
        repeatControl.onclick=()=>{repeat=!repeat;repeatControl.setAttribute("aria-pressed",String(repeat));repeatControl.style.color=repeat?"#D4AA70":"";updateQueueControls();};
        repeatControl.oncontextmenu=e=>{e.preventDefault();shuffleToggle();};
        repeatControl.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();repeatControl.click();}};
    }
    el("play").onclick=async()=>{try{renderPlayback(await api.library_playback_toggle());}catch(e){el("count").textContent=e.message;}};
    if(volume){
        volume.min=0;volume.max=100;volume.value=75;
        volume.oninput=()=>api.library_playback_volume(Number(volume.value)/100).catch(e=>{el("count").textContent=e.message;});
    }
    async function pollPlayback(){
        try{if(playbackId&&!playbackBusy){const serial=playbackSerial;const state=await api.library_playback_status();if(serial===playbackSerial&&!playbackBusy){renderPlayback(state);if(state.ended&&!endedHandled){endedHandled=true;await advance(1);}}}}
        catch(e){el("play").title=e.message;}
        finally{setTimeout(pollPlayback,250);}
    }
    pollPlayback();
    let audioAnalysisActive=null;
    function audioAnalysisDialog(ids){
        if(audioAnalysisActive){
            if(!audioAnalysisActive.open)audioAnalysisActive.showModal();
            return;
        }
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;border-radius:8px;padding:24px;width:min(520px,88vw);max-height:85vh;overflow:auto";
        const title=document.createElement("h3");title.textContent="Analisi BPM e tonalità";
        const status=document.createElement("p");status.setAttribute("role","status");status.setAttribute("aria-live","polite");status.textContent="Avvio analisi…";
        const progress=document.createElement("progress");progress.style.cssText="width:100%;accent-color:#d4aa70";progress.max=Math.max(1,ids.length);progress.setAttribute("aria-label","Avanzamento analisi audio");
        const summary=document.createElement("p");summary.textContent="0 / "+ids.length+" brani elaborati";
        const detail=document.createElement("p");detail.style.whiteSpace="pre-line";
        const controls=document.createElement("div");controls.className="actions";
        const stop=document.createElement("button");stop.textContent="Interrompi";stop.disabled=true;
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>dialog.close();
        controls.append(stop,close);dialog.append(title,status,progress,summary,detail,controls);
        let finished=false,stopping=false;
        audioAnalysisActive=dialog;
        const finish=()=>{finished=true;stop.disabled=true;if(audioAnalysisActive===dialog)audioAnalysisActive=null;if(!dialog.open)dialog.remove();};
        dialog.addEventListener("close",()=>{if(finished)dialog.remove();});
        document.body.append(dialog);dialog.showModal();
        stop.onclick=async()=>{
            stopping=true;stop.disabled=true;status.textContent="Interruzione dopo il brano in corso…";
            try{await api.library_analysis_cancel();}catch(e){stopping=false;stop.disabled=false;detail.textContent=e.message;}
        };
        async function render(state){
            const running=state.status==="running";
            const total=state.total,done=state.completed,failed=state.failed;
            progress.max=Math.max(1,total);
            // Single-track work has no measurable internal percentage.
            if(running&&total===1)progress.removeAttribute("value");else progress.value=done;
            summary.textContent=done+" / "+total+" brani elaborati"+(failed?" · Errori: "+failed:"");
            if(running){
                status.textContent=stopping?"Interruzione dopo il brano in corso…":"Analisi in corso… · Brano "+Math.min(done+1,total)+" di "+total;
                stop.disabled=stopping;
                el("count").textContent="Analisi BPM e tonalità: "+done+"/"+total;
                setTimeout(poll,500);
                return;
            }
            status.textContent=state.status==="cancelled"?"Analisi interrotta":failed?"Analisi terminata con errori":"Analisi terminata";
            detail.textContent=(state.errors||[]).slice(0,3).map(e=>e.message).join("\n");
            if(failed>3)detail.textContent+="\nAltri errori: "+(failed-3);
            finish();
            await refresh();
            el("count").textContent+=" · "+status.textContent+": "+done+"/"+total;
        }
        function showError(e){status.textContent="Impossibile verificare l’analisi";detail.textContent=e.message;progress.hidden=true;finish();el("count").textContent=e.message;}
        async function poll(){try{await render(await api.library_analysis_status());}catch(e){showError(e);}}
        (async()=>{try{await render(await api.library_analysis_start(ids));}catch(e){showError(e);}})();
    }
    // Temporary modal using the existing settings entry; no changes to the approved layout.
    // Independent web source. Results are suggestions, never written without confirmation.
    function renderAITrial(container,report){
        container.replaceChildren();
        const summary=document.createElement("p");
        summary.textContent=(report.saved?.some(p=>p.verified_catalog)?"Catalogo verificato e AI locale · ":"AI locale · ")+report.source_count+" fonti · "+report.seconds+" s · "+(report.candidate_count??report.proposals.length)+" candidati estratti · "+(report.selected_count??report.proposals.length)+" selezionati dall'AI · "+report.rejected+" ID non validi. "+(report.saved?.length?report.saved.length+" campi salvati automaticamente.":"Nessun dato salvato.");
        container.append(summary);
        const names={album:"Release",label:"Etichetta",genre:"Genere",year:"Anno",cover:"Pagina candidata per la copertina"};
        for(const note of report.catalog_notes||[]){const p=document.createElement("p");p.textContent=note;container.append(p);}
        if(report.manual_sources?.length){
            const p=document.createElement("p");p.textContent="Beatport: riferimenti consultabili separatamente, non utilizzati dall’AI.";container.append(p);
            for(const url of report.manual_sources){
                const b=document.createElement("button");b.textContent="Apri Beatport";b.onclick=()=>api.library_web_open(url).catch(e=>{p.textContent=e.message;});container.append(b);
            }
        }
        if(report.ai_error){const p=document.createElement("p");p.textContent="Risposta AI non valida: "+report.ai_error;container.append(p);}
        function show(proposal,parent){
            const row=document.createElement("p");
            const strong=document.createElement("strong");strong.textContent=(names[proposal.field]||proposal.field)+": "+proposal.value;
            const evidence=document.createElement("p");evidence.textContent="Evidenza: "+proposal.evidence+(proposal.support_count?" · "+proposal.support_count+" fonti collegate":"");
            const link=document.createElement("button");link.textContent="Apri fonte";link.onclick=()=>api.library_web_open(proposal.url).catch(e=>{evidence.textContent=e.message;});
            row.append(strong);parent.append(row,evidence,link);
        }
        for(const proposal of report.proposals)show(proposal,container);
        for(const conflict of report.conflicts){
            const p=document.createElement("p");p.textContent="Incongruenza · "+(names[conflict.field]||conflict.field)+": verifica le opzioni";
            container.append(p);
            for(const proposal of conflict.options)show(proposal,container);
        }
        if(report.cover_saved){
            const p=document.createElement("p");p.textContent="Copertina della release associata automaticamente · "+(report.cover_saved.provider==="discogs"?"Discogs":"Cover Art Archive");container.append(p);
        }
        if(report.cover_status){const p=document.createElement("p");p.textContent=report.cover_status;container.append(p);}
        if(report.cover_candidate){
            const p=document.createElement("p");p.textContent="Pagina candidata per la copertina originale (immagine non scaricata): "+report.cover_candidate.source_title;
            const link=document.createElement("button");link.textContent="Apri release";link.onclick=()=>api.library_web_open(report.cover_candidate.url).catch(e=>{p.textContent=e.message;});
            container.append(p,link);
        }
        if(report.unselected_candidates?.length){
            const p=document.createElement("p");p.textContent="Evidenze estratte, non confermate dall’AI";container.append(p);
            for(const candidate of report.unselected_candidates)show(candidate,container);
        }
        if(report.no_evidence?.length){
            const p=document.createElement("p");p.textContent="Nessuna evidenza disponibile nelle fonti per: "+report.no_evidence.map(f=>names[f]||f).join(", ")+". Non è un'incongruenza.";container.append(p);
        }
        if(!report.proposals.length&&!report.conflicts.length&&!report.cover_candidate&&!report.cover_saved&&!report.saved?.length&&!report.unselected_candidates?.length){
            const p=document.createElement("p");p.textContent="Nessuna proposta supportata dalle evidenze.";
            container.append(p);
        }
    }
    function addAIHelp(container){
        const p=document.createElement("p");p.textContent="AI sperimentale, facoltativa. Scarica i file una sola volta nella cartella Engine/AI: llama.cpp CPU x64 (tutte le DLL) e il modello Qwen GGUF ufficiale. Nessuna installazione o servizio cloud.";
        container.append(p);
        for(const [name,url] of [["Scarica motore CPU x64","https://github.com/ggml-org/llama.cpp/releases/download/b13414/llama-b13414-bin-win-cpu-x64.zip"],["Scarica modello Qwen (1,12 GB)","https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/qwen2.5-1.5b-instruct-q4_k_m.gguf"]]){
            const b=document.createElement("button");b.textContent=name;b.onclick=()=>api.library_web_open(url).catch(e=>{p.textContent=e.message;});container.append(b);
        }
    }
    async function webLookup(trackId){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:var(--panel-bg,#20383e);color:var(--text-color,#edf4f5);border:1px solid #d4aa70;border-radius:8px;padding:24px;width:min(760px,88vw);max-height:85vh;overflow:auto";
        const scheme=getComputedStyle(document.body).color;
        dialog.style.color=scheme;
        if(!document.body.style.colorScheme && matchMedia("(prefers-color-scheme: light)").matches && getComputedStyle(document.body).backgroundColor==="rgb(255, 255, 255)")dialog.style.background="#f3f5f4";
        const h=document.createElement("h3");h.textContent="Ricerca metadati · Web";
        const trackName=document.createElement("p");
        const note=document.createElement("p");note.textContent="Confronta artista, titolo e versione del brano. I dati esistenti non vengono sostituiti.";
        const status=document.createElement("p");status.setAttribute("role","status");
        const buttons=document.createElement("div");buttons.className="actions";buttons.style.cssText="flex-wrap:wrap";
        const results=document.createElement("div");
        const apiInfo=document.createElement("p");apiInfo.textContent="Ricerca integrata facoltativa: SerpApi (Google, piano gratuito senza carta) oppure Brave. Invia artista e titolo al servizio, non il file audio.";
        const token=document.createElement("input");token.type="password";token.autocomplete="off";token.placeholder="Chiave API";token.setAttribute("aria-label","Chiave API");
        const provider=document.createElement("select");provider.setAttribute("aria-label","Servizio web");for(const [v,n] of [["serpapi","Google · SerpApi"],["brave","Brave Search"]]){const o=document.createElement("option");o.value=v;o.textContent=n;provider.append(o);}
        const inputSource=document.createElement("input");inputSource.type="url";inputSource.placeholder="https://… pagina della release";inputSource.setAttribute("aria-label","Indirizzo della fonte");inputSource.style.width="100%";
        const fields=document.createElement("div");fields.style.cssText="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px";
        const formStatus=document.createElement("p");formStatus.setAttribute("role","status");
        const formTitle=document.createElement("h4");formTitle.textContent="Completa i dati mancanti";
        const sourceLabel=document.createElement("label");sourceLabel.textContent="Fonte verificata";sourceLabel.append(inputSource);
        const apiControls=document.createElement("div");apiControls.className="actions";apiControls.style.flexWrap="wrap";
        let busy=false,saving=false,configured=false,remaining=0,localFields=[],missingCover=false,lastSuggestion="",lastResults=[],aiRunning=false;
        const aiOutput=document.createElement("div");
        function button(label, fn, parent, canRun=()=>true){
            const b=document.createElement("button");b.textContent=label;b.enabledWhen=canRun;
            b.onclick=async()=>{if(busy||!canRun())return;busy=true;render();try{await fn();}catch(e){if(dialog.open)status.textContent=e.message;}finally{busy=false;render();}};
            parent.append(b);return b;
        }
        function render(){for(const b of dialog.querySelectorAll("button"))if(b.enabledWhen)b.disabled=busy||!b.enabledWhen();}
        for(const [name,source] of [["Cerca nel browser","web"],["Beatport","beatport"],["Traxsource","traxsource"],["Bandcamp","bandcamp"],["Cerca copertine","covers"]]){
            button(name,()=>api.library_web_search(trackId,source),buttons);
        }
        button("Associa immagine salvata",async()=>{const r=await api.library_web_cover(trackId);if(r.updated){missingCover=false;status.textContent="Copertina associata";await refresh(trackId);}},buttons,()=>missingCover);
        async function readState(){
            const s=await api.library_web_status();configured=s.configured;remaining=s.remaining;if(configured)provider.value=s.provider;
            if(dialog.open)status.textContent=configured?"Chiave impostata per questa sessione · "+remaining+" ricerche disponibili":"Ricerca nel browser pronta, senza chiave";
            render();
        }
        button("Configura chiave",async()=>{if(!token.value.trim())throw Error("Inserisci la chiave API personale");try{await api.library_web_configure(token.value,provider.value);}finally{token.value="";}await readState();},apiControls);
        button("Disconnetti",async()=>{await api.library_web_configure("",provider.value);results.replaceChildren();lastResults=[];aiOutput.replaceChildren();await readState();},apiControls,()=>configured);
        function chooseSource(result){
            inputSource.value=result.url;
            const labelInput=localFields.find(([field])=>field==="label")?.[1];
            if(labelInput && (!labelInput.value.trim() || labelInput.value===lastSuggestion)){
                labelInput.value=result.suggested_label||"";
                lastSuggestion=labelInput.value;
            }
            if(labelInput && result.suggested_label && labelInput.value===result.suggested_label){
                formStatus.textContent="Etichetta proposta: "+result.suggested_label+" · Verifica la release e conferma.";
            }else if(labelInput){
                formStatus.textContent="Controlla l'etichetta rispetto alla fonte selezionata.";
            }
        }
        function showResults(response,prefix){
            results.replaceChildren();lastResults=response.results||[];aiOutput.replaceChildren();remaining=response.remaining;
            status.textContent=prefix+response.results.length+" risultati web · "+remaining+" tentativi disponibili";
            const labels=response.labels||[];
            if(response.auto_applied){
                formStatus.textContent="Etichetta già completata automaticamente: "+response.auto_applied;
            }else if(labels.length===1 && !inputSource.value.trim() && localFields.some(([field,input])=>field==="label"&&!input.value.trim())){
                const source=response.results.find(r=>r.url===labels[0].sources[0]?.url);
                if(source)chooseSource(source);
            }else if(labels.length>1){
                formStatus.textContent="Le fonti propongono etichette diverse: scegli la release corretta.";
            }
            for(const result of response.results){
                const item=document.createElement("div");item.style.cssText="border-top:1px solid #607c8070;padding:12px 0";
                const title=document.createElement("strong");title.textContent=result.title;
                const snippet=document.createElement("p");snippet.textContent=result.description;
                const url=document.createElement("div");url.textContent=result.url;url.style.cssText="overflow-wrap:anywhere;font-size:12px";
                item.append(title,snippet,url);
                if(result.suggested_label){
                    const proposal=document.createElement("p");
                    proposal.textContent="Etichetta proposta: "+result.suggested_label+(result.label_match==="exact"?" · Titolo e artista corrispondenti":" · Da verificare");
                    item.append(proposal);
                }
                const actions=document.createElement("div");actions.className="actions";
                button("Apri fonte",()=>api.library_web_open(result.url),actions);
                button("Usa come fonte",async()=>{chooseSource(result);inputSource.focus();},actions,()=>localFields.length>0);
                item.append(actions);results.append(item);
            }
            render();
        }
        button("Cerca nell'app",async()=>{
            status.textContent="Ricerca web in corso…";results.replaceChildren();lastResults=[];aiOutput.replaceChildren();
            try{
                const response=await api.library_web_find(trackId);
                if(dialog.open)showResults(response,"");
            }catch(e){const s=await api.library_web_status();remaining=s.remaining;throw e;}
        },apiControls,()=>configured&&remaining>0);
        const autoLabel=document.createElement("input");autoLabel.type="checkbox";
        const autoLabelOption=document.createElement("label");
        autoLabelOption.style.display="block";autoLabelOption.append(autoLabel,document.createTextNode(" Salva metadati e copertine mancanti da cataloghi verificati e AI (Discogs e MusicBrainz/Cover Art Archive)"));
        function showAICompletion(report){
            renderAITrial(aiOutput,report);
            for(const saved of report.saved||[]){
                const p=document.createElement("p");p.textContent="Salvato automaticamente: "+({album:"Release",label:"Etichetta",genre:"Genere",year:"Anno"}[saved.field]||saved.field)+" · "+saved.value;aiOutput.append(p);
            }
            const choices=document.createElement("div");
            const selected=[];
            const labels={album:"Release",label:"Etichetta",genre:"Genere",year:"Anno"};
            function choice(option,conflict){
                const row=document.createElement("label");row.style.display="block";
                const input=document.createElement("input");
                input.type=conflict?"radio":"checkbox";input.name="ai-"+report.review_id+"-"+option.field;
                input.checked=!conflict;
                row.append(input,document.createTextNode(" "+labels[option.field]+": "+option.value));
                choices.append(row);selected.push([input,option.id]);
            }
            for(const p of report.proposals)choice(p,false);
            for(const c of report.conflicts){
                const group=document.createElement("p");group.textContent="Scegli "+labels[c.field]+" (facoltativo)";choices.append(group);
                for(const option of c.options)choice(option,true);
                const skip=document.createElement("label");skip.style.display="block";
                const input=document.createElement("input");input.type="radio";input.name="ai-"+report.review_id+"-"+c.field;input.checked=true;
                skip.append(input,document.createTextNode(" Non decidere ora"));choices.append(skip);
            }
            if(selected.length){
                const title=document.createElement("h4");title.textContent="Applica i dati mancanti";aiOutput.append(title,choices);
                const save=button("Salva dati selezionati",async()=>{
                    const ids=selected.filter(([input])=>input.checked).map(([,id])=>id);
                    if(!ids.length)throw Error("Seleziona almeno un dato");
                    saving=true;close.disabled=true;
                    try{
                        const result=await api.library_ai_confirm(trackId,report.review_id,ids);
                        status.textContent=result.updated+" campi completati";
                        await refreshFilterOptions();await refresh(trackId);
                        dialog.close();
                    }finally{saving=false;close.disabled=false;}
                },aiOutput,()=>selected.some(([input])=>input.checked));
                choices.addEventListener("change",render);
            }
        }
        button("Cerca e analizza con AI",async()=>{
            aiOutput.replaceChildren();results.replaceChildren();lastResults=[];
            status.textContent="Ricerca e analisi AI del brano in corso… (una richiesta web)";
            const p=document.createElement("p");p.textContent="Ricerca in rete, verifica della release nei cataloghi autorizzati e interpretazione locale. Beatport è consultabile separatamente.";
            const cancel=document.createElement("button");cancel.textContent="Interrompi AI";cancel.onclick=()=>{cancel.disabled=true;api.library_ai_cancel().catch(e=>{p.textContent=e.message;});};
            aiOutput.append(p,cancel);
            aiRunning=true;
            const allowAuto=autoLabel.checked;
            autoLabel.disabled=true;
            try{
                const report=await api.library_ai_find(trackId,allowAuto);
                if(!dialog.open)return;
                remaining=report.remaining;
                status.textContent=remaining+" richieste web disponibili";
                if(report.complete||report.no_results){
                    aiOutput.replaceChildren();
                    p.textContent=report.complete?"Brano già completo. Nessuna ricerca effettuata.":"Nessun risultato web. Non è un’incongruenza.";
                    aiOutput.append(p);return;
                }
                if(report.cover_saved)missingCover=false;
                if(report.saved?.length||report.cover_saved){
                    for(const saved of report.saved||[]){
                        const entry=localFields.find(([field])=>field===saved.field);
                        if(entry){entry[1].parentElement.remove();localFields=localFields.filter(x=>x!==entry);}
                    }
                    await refreshFilterOptions();await refresh(trackId);
                }
                showAICompletion(report);
            }catch(e){
                if(dialog.open){aiOutput.replaceChildren();p.textContent=e.message;aiOutput.append(p);}
                await readState();
            }finally{aiRunning=false;autoLabel.disabled=false;}
        },apiControls,()=>configured&&remaining>0&&(localFields.length>0||missingCover));
        button("Prova AI locale",async()=>{
            aiOutput.replaceChildren();
            const p=document.createElement("p");p.textContent="Analisi AI locale in corso… Caricamento e analisi possono richiedere fino a circa due minuti.";
            const cancel=document.createElement("button");cancel.textContent="Interrompi AI";cancel.onclick=()=>api.library_ai_cancel();
            aiOutput.append(p,cancel);
            try{
                const state=await api.library_ai_status();
                if(!state.engine||!state.model){aiOutput.replaceChildren();addAIHelp(aiOutput);return;}
                aiRunning=true;
                const report=await api.library_ai_review(trackId,lastResults);
                if(dialog.open)renderAITrial(aiOutput,report);
            }catch(e){if(dialog.open){aiOutput.replaceChildren();const error=document.createElement("p");error.textContent=e.message;aiOutput.append(error);}}
            finally{aiRunning=false;}
        },apiControls,()=>lastResults.length>0&&(localFields.length>0||missingCover));
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>{if(!saving)dialog.close();};
        const confirm=button("Conferma dati mancanti",async()=>{
            const changes=Object.fromEntries(localFields.map(([name,input])=>[name,input.value.trim()]).filter(([,value])=>value));
            if(!Object.keys(changes).length){formStatus.textContent="Inserisci almeno un dato mancante";return;}
            if(!inputSource.value.trim()){formStatus.textContent="Inserisci l'indirizzo della pagina verificata";return;}
            saving=true;close.disabled=true;
            try{
                const response=await api.library_web_confirm(trackId,changes,inputSource.value.trim());
                formStatus.textContent=response.updated+" campi completati";
                if(dialog.open)dialog.close();
                await refreshFilterOptions();await refresh(trackId);
            }catch(e){formStatus.textContent=e.message;}
            finally{saving=false;close.disabled=false;}
        },document.createDocumentFragment(),()=>localFields.length>0);
        const advanced=document.createElement("details"), advancedTitle=document.createElement("summary");
        advancedTitle.textContent="Fonti e AI avanzate (opzionali)";
        advanced.append(advancedTitle,apiInfo,provider,token,autoLabelOption,apiControls,status,aiOutput,results);
        dialog.append(h,trackName,note,buttons,formTitle,fields,sourceLabel,formStatus,confirm,advanced,close);
        dialog.addEventListener("cancel",e=>{if(saving)e.preventDefault();});
        dialog.addEventListener("close",()=>{if(aiRunning)api.library_ai_cancel().catch(()=>{});token.value="";dialog.remove();},{once:true});
        document.body.append(dialog);dialog.showModal();
        busy=true;render();
        try{
            const row=await api.library_web_missing(trackId);
            if(!dialog.open)return;
            trackName.textContent=[row.artist,row.title].filter(Boolean).join(" — ");missingCover=row.missing_cover;
            const names={album:"Release",label:"Etichetta",genre:"Genere",year:"Anno"};
            for(const field of row.missing){
                const label=document.createElement("label");label.textContent=names[field];
                const input=document.createElement("input");input.style.width="100%";input.maxLength=field==="year"?4:250;if(field==="year")input.inputMode="numeric";
                label.append(input);fields.append(label);localFields.push([field,input]);
            }
            if(!localFields.length){formStatus.textContent="Release, etichetta, genere e anno sono già presenti.";inputSource.disabled=true;}
            await readState();
            const pending=await api.library_web_pending(trackId);
            if(dialog.open&&pending.results.length)showResults(pending,"Ricerca in background: ");
            const aiPending=await api.library_ai_pending(trackId);
            if(dialog.open&&aiPending)showAICompletion(aiPending);
        }catch(e){status.textContent=e.message;}
        finally{busy=false;render();}
    }
    // Session-local batch review: no extra network calls when reviewing a found source.
    function webQueueSettings(){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;border-radius:8px;padding:24px;width:min(760px,88vw);max-height:85vh;overflow:auto";
        const title=document.createElement("h3");title.textContent="Ricerca web automatica · Test";
        const explanation=document.createElement("p");explanation.textContent="Ricerca fino a 10 brani con etichetta mancante. Per ora il recupero web automatico delle copertine non è attivo. SerpApi: piano gratuito senza carta; Brave: chiave personale e account con carta. Ogni ricerca usa il credito del servizio. Vengono inviati solo artista e titolo; i risultati restano in memoria fino alla chiusura dell'app. Verifica la release prima di salvare; puoi anche autorizzare il salvataggio automatico delle sole etichette concordanti.";
        const service=document.createElement("select");service.setAttribute("aria-label","Servizio di ricerca");
        for(const [v,n] of [["serpapi","Google · SerpApi"],["brave","Brave Search"]]){const o=document.createElement("option");o.value=v;o.textContent=n;service.append(o);}
        const token=document.createElement("input");token.type="password";token.placeholder="Chiave API personale";token.autocomplete="off";token.setAttribute("aria-label","Chiave API");
        const autoLabel=document.createElement("input");autoLabel.type="checkbox";
        const autoLabelRow=document.createElement("p");const autoLabelText=document.createElement("label");
        autoLabelText.append(autoLabel,document.createTextNode(" Completa automaticamente l’etichetta mancante se una fonte di catalogo e un secondo sito con il mix corrispondente concordano"));
        autoLabelRow.append(autoLabelText);
        const controls=document.createElement("div");controls.className="actions";controls.style.flexWrap="wrap";
        const status=document.createElement("p");status.setAttribute("role","status");
        const output=document.createElement("div");const aiOutput=document.createElement("div");
        let aiRunning=false,busy=false,polling=false,state={configured:false,remaining:0,background_remaining:0},previous="";
        function render(){
            for(const b of controls.querySelectorAll("button"))b.disabled=busy||!b.allowed();
            autoLabel.disabled=busy||!!state.background_remaining||!!state.background_inflight;
            status.textContent=(state.configured?(state.provider==="serpapi"?"SerpApi":"Brave")+" · "+state.remaining+" richieste disponibili":"Nessuna chiave configurata")+
                " · "+(state.background_inflight?"Ricerca in corso · "+state.background_remaining+" richieste rimanenti":state.background_retry_seconds?"Attesa rete "+state.background_retry_seconds+" s · "+state.background_remaining+" richieste rimanenti":state.background_remaining?"Test attivo: "+state.background_remaining+" richieste rimanenti":"Test non attivo")+
                " · "+(state.searched||0)+" brani cercati · "+(state.background_failed||0)+" errori · "+(state.no_match||0)+" senza risultati · "+(state.pending_count||0)+" con risultati · "+(state.auto_label_count||0)+" etichette completate"+
                (state.background_error?" · Ultimo problema: "+(state.background_last_failed?state.background_last_failed+" · ":"")+state.background_error:"");
        }
        function button(label,fn,allowed=()=>true){
            const b=document.createElement("button");b.textContent=label;b.allowed=allowed;b.onclick=async()=>{
                if(busy||!allowed())return;busy=true;render();
                try{await fn();if(dialog.open)await update();}
                catch(e){status.textContent=e.message;}
                finally{busy=false;for(const x of controls.querySelectorAll("button"))x.disabled=!x.allowed();}
            };
            controls.append(b);return b;
        }
        async function update(){
            if(polling)return;
            polling=true;
            try{
                state=await api.library_web_status();if(!dialog.open)return;
                if(state.configured)service.value=state.provider;
                const list=await api.library_web_pending_list();if(!dialog.open)return;
                const hash=JSON.stringify(list);
                if(hash!==previous){
                    previous=hash;output.replaceChildren();
                    if(!list.length){const p=document.createElement("p");p.textContent="Nessun risultato in attesa.";output.append(p);}
                    for(const row of list){
                        const line=document.createElement("p");const text=document.createTextNode([row.artist,row.title].filter(Boolean).join(" — ")+" · "+row.count+" risultati "+(row.auto_applied?"· Etichetta salvata: "+row.auto_applied+" ":row.labels?.length===1?"· Etichetta proposta: "+row.labels[0].label+" · "+row.labels[0].domain_count+" siti concordanti ":row.labels?.length>1?"· Etichette discordanti ":""));
                        const open=document.createElement("button");open.textContent="Verifica";open.onclick=()=>{dialog.close();webLookup(row.track_id);};
                        const dismiss=document.createElement("button");dismiss.textContent="Scarta";dismiss.onclick=async()=>{dismiss.disabled=true;try{await api.library_web_dismiss(row.track_id);await update();}catch(e){status.textContent=e.message;dismiss.disabled=false;}};
                        line.append(text,open,dismiss);output.append(line);
                    }
                }
                render();
            }finally{polling=false;}
        }
        button("Ottieni chiave gratuita",()=>api.library_web_open("https://serpapi.com/users/sign_up"));
        button("Configura",async()=>{if(!token.value.trim())throw Error("Inserisci la chiave personale");try{await api.library_web_configure(token.value,service.value);}finally{token.value="";}});
        button("Avvia test (10 brani)",()=>api.library_web_background_start(autoLabel.checked),()=>state.configured&&state.remaining>0&&!state.background_remaining&&!state.background_inflight);
        button("Ferma test",()=>api.library_web_background_stop(),()=>state.background_remaining>0||state.background_inflight);
        button("Prova AI locale (campione)",async()=>{
            aiOutput.replaceChildren();
            const p=document.createElement("p");p.textContent="Campione Dutch Force · analisi AI locale in corso… nessun credito web utilizzato.";
            const cancel=document.createElement("button");cancel.textContent="Interrompi AI";cancel.onclick=()=>api.library_ai_cancel();
            aiOutput.append(p,cancel);
            try{
                const state=await api.library_ai_status();
                if(!state.engine||!state.model){aiOutput.replaceChildren();addAIHelp(aiOutput);return;}
                aiRunning=true;
                const report=await api.library_ai_demo();
                if(dialog.open)renderAITrial(aiOutput,report);
            }catch(e){if(dialog.open){aiOutput.replaceChildren();const error=document.createElement("p");error.textContent=e.message;aiOutput.append(error);}}
            finally{aiRunning=false;}
        },()=>!state.background_remaining&&!state.background_inflight);
        button("Disconnetti",()=>api.library_web_configure("",service.value),()=>state.configured);
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>dialog.close();
        dialog.append(title,explanation,service,token,autoLabelRow,controls,status,aiOutput,output,close);
        document.body.append(dialog);dialog.showModal();render();
        const timer=setInterval(()=>{if(!busy&&dialog.open)update().catch(e=>status.textContent=e.message);},1500);
        dialog.addEventListener("close",()=>{if(aiRunning)api.library_ai_cancel().catch(()=>{});clearInterval(timer);token.value="";dialog.remove();},{once:true});
        update().catch(e=>status.textContent=e.message);
    }
    function discogsReset(trackId){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:24px;max-width:85vw";
        const title=document.createElement("h3");title.textContent="Ripristina metadati originali";
        dialog.append(title);
        const fields=[];
        for(const [field,name] of Object.entries({title:"Titolo",artist:"Artista",album:"Release",label:"Etichetta",genre:"Genere",year:"Anno"})){
            const row=document.createElement("p"),label=document.createElement("label"),check=document.createElement("input");
            check.type="checkbox";fields.push([field,check]);label.append(check,document.createTextNode(" "+name));row.append(label);dialog.append(row);
        }
        const status=document.createElement("p");status.setAttribute("role","status");
        const confirm=document.createElement("button");confirm.textContent="Ripristina selezionati";
        const close=document.createElement("button");close.textContent="Annulla";close.onclick=()=>dialog.close();
        confirm.onclick=async()=>{
            const chosen=fields.filter(([,c])=>c.checked).map(([f])=>f);
            if(!chosen.length){status.textContent="Seleziona almeno un campo";return;}
            confirm.disabled=true;
            try{await api.discogs_reset(trackId,chosen);if(dialog.open)dialog.close();await refresh(trackId);}
            catch(e){status.textContent=e.message;}finally{confirm.disabled=false;}
        };
        dialog.append(status,confirm,close);dialog.addEventListener("close",()=>dialog.remove(),{once:true});
        document.body.append(dialog);dialog.showModal();
    }
    async function discogsLookup(trackId, batch=null){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;border-radius:8px;padding:24px;width: min(720px,85vw);max-height:80vh;overflow:auto";
        const heading=document.createElement("h3");heading.textContent="Ricerca metadati · Discogs"+(batch?" · "+batch.index+"/"+batch.total:"");
        const track=visibleTracks.find(t=>t.id===trackId);
        const description=document.createElement("p");description.textContent=track?[track.artist,track.title].filter(Boolean).join(" — "):"";
        let outcome={updated:0, skipped:true}, finish, committing=false;
        const finished=new Promise(resolve=>{finish=resolve;});
        const progress=document.createElement("progress");
        if(batch){progress.max=batch.total;progress.value=batch.index-1;progress.setAttribute("aria-label","Avanzamento recupero metadati");}
        const status=document.createElement("p");status.setAttribute("role","status");
        const results=document.createElement("div");
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>{if(!committing)dialog.close();};
        dialog.append(heading,description);
        if(batch){
            dialog.append(progress);
            close.textContent="Salta brano";
            const stop=document.createElement("button");stop.textContent="Interrompi recupero";
            stop.onclick=()=>{if(!committing){outcome.cancelled=true;dialog.close();}};
            dialog.append(status,results,close,stop);
            dialog.addEventListener("cancel",event=>{if(committing)event.preventDefault();else outcome.cancelled=true;});
        }else{
            dialog.append(status,results,close);
            dialog.addEventListener("cancel",event=>{if(committing)event.preventDefault();});
        }
        dialog.addEventListener("close",()=>{dialog.remove();finish(outcome);},{once:true});
        document.body.append(dialog);dialog.showModal();
        const button=(label,fn)=>{const b=document.createElement("button");b.textContent=label;b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){status.textContent=e.message;outcome.error=true;}finally{b.disabled=false;}};return b;};
        async function search(){
            results.replaceChildren();status.textContent="Ricerca in corso…";
            const releases=await api.discogs_search(trackId);
            if(!dialog.open)return;
            status.textContent=releases.length+" release trovate";
            if(!releases.length){
                status.textContent="Nessuna release trovata per questo brano.";
                if(batch){outcome.noMatch=true;dialog.close();}
                return;
            }
            for(const release of releases){
                const row=document.createElement("p");
                row.append(button(String(release.release_display||release.title||release.external_id)+" · "+(release.year||"—"),()=>matches(release.external_id)));
                results.append(row);
            }
        }
        async function matches(id){
            results.replaceChildren();status.textContent="Confronto versioni…";
            const response=await api.discogs_candidates(trackId,id);
            if(!dialog.open)return;
            status.textContent=response.candidates.length+" versioni compatibili";
            results.append(button("Torna alle release",search));
            for(const candidate of response.candidates){
                const row=document.createElement("p");
                row.append(button(candidate.track.title+" · "+candidate.score+"/100"+(candidate.version_conflict?" · Versione differente":""),()=>showProposal(candidate,response.release)));
                results.append(row);
            }
        }
        function showProposal(candidate,release){
            results.replaceChildren();status.textContent="Seleziona solo i campi da aggiornare";
            results.append(button("Torna alle versioni",()=>matches(release.external_id)));
            const imageUrl=release.images?.[0]?.url;
            if(imageUrl){
                const previewButton=button("Anteprima copertina",async()=>{
                    const src=await api.discogs_artwork_preview(imageUrl);
                    if(!dialog.open||!previewButton.isConnected)return;
                    if(typeof src!=="string"||!src.startsWith("data:image/jpeg;base64,"))throw new Error("Anteprima non valida");
                    const image=document.createElement("img");image.src=src;image.alt="Copertina release Discogs";image.style.cssText="display:block;max-width:220px;max-height:220px;object-fit:contain";
                    previewButton.replaceWith(image);
                });
                results.append(previewButton);
            }
            const fields=[];
            const names={title:"Titolo",artist:"Artista",album:"Release",label:"Etichetta",genre:"Genere",year:"Anno"};
            for(const change of candidate.proposal.changes){
                const line=document.createElement("p"),label=document.createElement("label"),check=document.createElement("input");
                check.type="checkbox";check.checked=change.current===null||change.current===undefined||String(change.current).trim()==="";fields.push([change.field,check]);
                label.append(check,document.createTextNode(" "+(names[change.field]||change.field)+": "+(change.current??"—")+" → "+change.proposed));line.append(label);results.append(line);
            }
            if(!fields.length){status.textContent="Nessuna differenza nei metadati";return;}
            results.append(button("Conferma campi selezionati",async()=>{
                const chosen=fields.filter(([,check])=>check.checked).map(([field])=>field);
                if(!chosen.length){status.textContent="Seleziona almeno un campo";return;}
                committing=true;
                for(const b of dialog.querySelectorAll("button"))b.disabled=true;
                try{
                    const result=await api.discogs_confirm(candidate.proposal_id,chosen);
                    outcome.updated=result.updated||0;outcome.skipped=false;
                    if(dialog.open)dialog.close();
                    if(!batch)await refresh(trackId);
                }catch(e){outcome.error=true;throw e;}
                finally{committing=false;for(const b of dialog.querySelectorAll("button"))b.disabled=false;}
            }));
        }
        try{await search();}catch(e){status.textContent=e.message;outcome.error=true;if(batch&&dialog.open)dialog.close();}
        return finished;
    }
    async function discogsRecover(ids){
        let updated=0, fields=0, skipped=0, errors=0, noMatch=0, processed=0;
        for(const [index,id] of ids.entries()){
            const result=await discogsLookup(id,{index:index+1,total:ids.length});
            if(result.cancelled)break;
            processed++;
            if(result.updated){updated++;fields+=result.updated;}
            else if(result.error)errors++;
            else if(result.noMatch)noMatch++;
            else skipped++;
        }
        await refreshFilterOptions();
        await refresh();
        alert("Recupero Discogs: "+processed+"/"+ids.length+" brani esaminati, "+updated+" aggiornati ("+fields+" campi), "+skipped+" saltati, "+noMatch+" senza risultati, "+errors+" errori."+(processed<ids.length?" Recupero interrotto.":""));
    }
    function libraryScanDialog(requestedIds=null){
        const ids=Array.isArray(requestedIds)?requestedIds:(selection.size?[...selection]:null);
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;border-radius:8px;padding:24px;width:min(640px,88vw);max-height:85vh;overflow:auto";
        const title=document.createElement("h3");title.textContent=ids?"Analizza selezione":"Analizza libreria";
        const explanation=document.createElement("p");
        explanation.textContent=(ids?ids.length+" brani selezionati. ":"Tutta la libreria. ")+"Controlla solo i dati mancanti, senza modificare i file audio."; 
        const summary=document.createElement("p");summary.setAttribute("role","status");summary.setAttribute("aria-live","polite");summary.style.whiteSpace="pre-line";
        const progress=document.createElement("progress");progress.style.width="100%";progress.setAttribute("aria-label","Avanzamento analisi");
        const detail=document.createElement("p"),review=document.createElement("div"),visual=document.createElement("div");
        const controls=document.createElement("div");controls.className="actions";controls.style.flexWrap="wrap";
        const start=document.createElement("button"),pause=document.createElement("button"),close=document.createElement("button");
        close.textContent="Chiudi";close.onclick=()=>dialog.close();
        controls.append(start,pause,close);
        let busy=false,polling=false,state=null,timer,reviewKey="",visualStarted=false,visualRunning=false,cancelReview=null;
        const fields={artist:"Artista",title:"Titolo",album:"Release",label:"Etichetta",genre:"Genere",year:"Anno",cover:"Copertina",bpm:"BPM",key:"Tonalità"};
        const names={cover:"Copertine locali",audio:"BPM e tonalità locali",musicbrainz:"MusicBrainz",itunes:"iTunes",coverart:"Cover Art Archive",web:"Ricerca web",ai:"AI locale e ricerca web"};
        function render(){
            if(!state)return;
            title.textContent=state.scope==="selection"?"Analizza selezione":"Analizza libreria";
            summary.textContent="Brani considerati: "+state.total+"\nGià completi, ignorati: "+state.skipped+"\nDa analizzare: "+state.targets+"\nNon disponibili: "+state.unavailable
                +(state.started?"\nCompletati: "+state.completed+" · Da verificare: "+state.unresolved+" · Rimanenti: "+state.pending+
                (state.changed?"\nFile rimossi o cambiati: "+state.changed:"")+(state.errors?" · Brani con errori: "+state.errors:""):"");
            progress.hidden=!state.started;
            progress.max=Math.max(1,state.targets);progress.value=state.started?(state.targets?state.targets-state.pending:1):0;
            detail.textContent=(state.started?(state.active?(state.paused?"In pausa":state.current?(names[state.current.stage]||state.current.stage)+" — "+state.current.title:state.retry_seconds?"In attesa di rete · "+state.retry_seconds+" s":"Analisi in corso…"):"Analisi terminata. I dati non reperiti restano da verificare."):"Pronta per l'analisi.")
                +"\nFonti abilitate: "+state.stages.map(x=>names[x]).join(", ")+"."
                +Object.entries(state.deferred_sources||{}).map(([source,reason])=>"\n"+(names[source]||source)+" sospesa: "+reason).join("")
                +(Object.keys(state.deferred_sources||{}).length?"\nLe altre fonti proseguono. I dati non recuperati restano da verificare; puoi riprovare al termine.":"")
                +(state.ai_limit?"\nBrani esaminati con AI: "+state.ai_processed+"/"+state.ai_limit:"");
            detail.style.whiteSpace="pre-line";
            explanation.textContent=(state.scope==="selection"?"Selezione · ":"Libreria · ")+state.total+" brani. Controlla solo i dati mancanti, senza modificare i file audio.";
            start.textContent=state.active?"Analisi avviata":state.started?(Object.keys(state.deferred_sources||{}).length?"Riprova fonti e dati mancanti":"Riprova dati mancanti"):"Avvia analisi";
            start.disabled=busy||state.active||visualRunning||!state.targets;
            pause.textContent=state.paused?"Riprendi":"Metti in pausa";
            pause.disabled=busy||!state.active;
            const key=JSON.stringify([state.review||[],state.ai_review||[]]);
            if(key!==reviewKey){
                reviewKey=key;review.replaceChildren();
                if(state.ai_review?.length){
                    const heading=document.createElement("h4");heading.textContent="Risultati AI da confermare";review.append(heading);
                    for(const item of state.ai_review){
                        const p=document.createElement("p");p.append(document.createTextNode(item.title+" · "+item.conflicts+" incongruenze, "+item.proposals+" proposte "));
                        const b=document.createElement("button");b.textContent="Apri risultati AI";b.onclick=()=>{dialog.close();webLookup(item.id);};p.append(b);review.append(p);
                    }
                }
                if(state.review?.length){
                    const heading=document.createElement("h4");heading.textContent="Esito analisi locale (primi "+state.review.length+")";review.append(heading);
                    for(const item of state.review){
                        const p=document.createElement("p");
                        p.append(document.createTextNode(item.artist+" — "+item.title+" · "+item.missing.map(f=>fields[f]||f).join(", ")+" "));
                        if(item.missing.some(f=>["album","label","genre","year","cover"].includes(f))&&item.artist&&item.title){
                            const b=document.createElement("button");b.textContent="Verifica manuale";b.onclick=()=>{if(!visualRunning){dialog.close();webLookup(item.id);}};p.append(b);
                        }
                        review.append(p);
                    }
                }
            }
            if(state.started&&!state.active&&!busy&&!visualStarted&&dialog.open){
                visualStarted=true;
                const candidates=(state.review||[]).filter(item=>item.artist&&item.title&&item.missing.some(f=>["album","label","genre","year","cover"].includes(f))).slice(0,5);
                if(candidates.length)visualBatch(candidates);
            }
        }
        async function visualBatch(candidates){
            visualRunning=true;
            start.disabled=true;
            const heading=document.createElement("h4");
            heading.textContent="Consultazione visiva · Beatport";
            const status=document.createElement("p"),proposal=document.createElement("div");
            visual.replaceChildren(heading,status,proposal);
            let accepted=0,unmatched=0,stopped=false;
            try{
                for(let i=0;i<candidates.length&&dialog.open;i++){
                    const item=candidates[i];
                    status.textContent=(i+1)+"/"+candidates.length+" · "+item.artist+" — "+item.title;
                    proposal.replaceChildren();
                    let found, offlineFallback=false;
                    try{found=await api.library_visual_find(item.id);}
                    catch(error){status.textContent="Consultazione interrotta: "+error.message;stopped=true;break;}
                    if(!dialog.open)break;
                    if(found.status==="cancelled"){stopped=true;break;}
                    if(found.manual_screenshot){
                        const failed=found.status==="unavailable";
                        status.textContent=found.message||"Nessuna corrispondenza visiva certa.";
                        const read=document.createElement("button"),skip=document.createElement("button");
                        read.textContent="Leggi screenshot Beatport";skip.textContent=failed?"Interrompi":"Salta";
                        proposal.append(read,skip);
                        const choice=await new Promise(resolve=>{
                            cancelReview=()=>resolve(false);
                            read.onclick=()=>resolve(true);skip.onclick=()=>resolve(false);
                        });
                        cancelReview=null;proposal.replaceChildren();
                        if(!dialog.open)break;
                        if(choice){
                            offlineFallback=failed;
                            try{found=await api.library_visual_find(item.id,true);}
                            catch(error){status.textContent="Screenshot non letto: "+error.message;stopped=true;break;}
                            if(!dialog.open)break;
                            if(failed&&found.status==="cancelled"){stopped=true;break;}
                        }else if(failed){stopped=true;break;}
                    }
                    if(found.status==="unavailable"){
                        status.textContent=found.message+". I dati rimangono da verificare.";stopped=true;break;
                    }
                    if(found.status!=="review"){if(found.status==="no_match"||found.status==="cancelled")unmatched++;if(offlineFallback)break;continue;}
                    const note=document.createElement("p");
                    note.textContent=found.mix_unverified?"Versione del mix non indicata nella scheda: verifica prima di confermare.":"Verifica i dati letti dalla pagina prima di confermare.";
                    proposal.append(note);
                    if(found.visual_unverified){
                        const warning=document.createElement("p");
                        warning.textContent="Corrispondenza da verificare: "+(found.review_reason||"OCR incerto")+". Controlla l'intestazione acquisita e seleziona soltanto i dati corretti.";
                        proposal.append(warning);
                        if(found.header_preview?.startsWith("data:image/jpeg;base64,")){
                            const header=document.createElement("img");
                            header.src=found.header_preview;header.alt="Intestazione acquisita da Beatport";
                            header.style.cssText="display:block;width:100%;height:auto;object-fit:contain;margin:8px 0";
                            proposal.append(header);
                        }
                    }else if(found.artist_unverified){
                        const warning=document.createElement("p");
                        warning.textContent="Artisti da verificare: nella scheda sono stati letti "+found.artist_read+"; nel brano sono presenti "+found.artist_expected+". Album e anno coincidono. Controlla la fonte, poi seleziona i dati da salvare.";
                        proposal.append(warning);
                    }
                    const source=document.createElement("p");source.textContent=found.url;source.style.cssText="font-size:12px;overflow-wrap:anywhere";proposal.append(source);
                    const inputs=[];
                    for(const change of found.changes){
                        const line=document.createElement("label"),check=document.createElement("input");
                        check.type="checkbox";check.checked=!found.artist_unverified&&!found.visual_unverified;
                        line.style.display="block";line.append(check,document.createTextNode(" "+(fields[change.field]||change.field)+": "+change.value));
                        proposal.append(line);inputs.push([check,change.field]);
                    }
                    let coverCheck=null;
                    if(found.cover?.startsWith("data:image/jpeg;base64,")){
                        const image=document.createElement("img");image.src=found.cover;image.alt="Copertina proposta";
                        image.style.cssText="display:block;width:130px;height:130px;object-fit:contain;margin:8px 0";
                        coverCheck=document.createElement("input");coverCheck.type="checkbox";coverCheck.checked=!found.artist_unverified&&!found.visual_unverified;
                        const label=document.createElement("label");label.append(coverCheck,document.createTextNode(" Copertina"));
                        proposal.append(image,label);
                    }
                    const buttons=document.createElement("div");buttons.className="actions";
                    const save=document.createElement("button"),skip=document.createElement("button");
                    save.textContent="Conferma";skip.textContent="Salta";buttons.append(save,skip);proposal.append(buttons);
                    const choice=await new Promise(resolve=>{
                        cancelReview=()=>resolve(null);
                        skip.onclick=()=>resolve(null);
                        save.onclick=()=>resolve({fields:inputs.filter(([check])=>check.checked).map(([,field])=>field),cover:!!coverCheck?.checked});
                    });
                    cancelReview=null;
                    if(!dialog.open)break;
                    if(choice&&(choice.fields.length||choice.cover)){
                        try{
                            const result=await api.library_visual_confirm(found.id,choice.fields,choice.cover);
                            if(result.updated||result.cover)accepted++;
                        }catch(error){status.textContent="Conferma non riuscita: "+error.message;stopped=true;break;}
                    }
                    if(offlineFallback)break;
                }
                proposal.replaceChildren();
                if(dialog.open){
                    if(!stopped)status.textContent="Consultazione terminata · "+accepted+" brani aggiornati · "+unmatched+" senza corrispondenza. Massimo 5 brani per passaggio.";
                    if(accepted){await refreshFilterOptions();await refresh();}
                }
            }finally{
                visualRunning=false;
                if(dialog.open&&state)start.disabled=state.active||!state.targets;
            }
        }
        async function update(){
            if(polling||busy||!dialog.open)return;
            polling=true;
            try{const next=await api.library_scan_status();if(dialog.open&&!busy){state=next;render();}}
            catch(e){if(dialog.open)detail.textContent=e.message;}
            finally{polling=false;}
        }
        async function action(fn){
            if(busy)return;busy=true;render();
            let error="";
            try{state=await fn();}
            catch(e){error=e.message;}
            finally{busy=false;if(dialog.open){render();if(error){detail.textContent=error;if(!state)start.disabled=false;}else await update();}}
        }
        start.onclick=()=>{visualStarted=false;visual.replaceChildren();action(()=>api.library_scan_start(false,10,ids));};
        pause.onclick=()=>action(async()=>{await api.library_enrichment_configure(!state.paused,null,false,null,null);return api.library_scan_status();});
        start.textContent="Avvia analisi";start.disabled=pause.disabled=true;progress.hidden=true;
        summary.textContent="Controllo della libreria…";
        dialog.append(title,explanation,summary,progress,detail,controls,visual,review);
        dialog.addEventListener("close",()=>{clearInterval(timer);if(cancelReview)cancelReview();dialog.remove();},{once:true});
        document.body.append(dialog);dialog.showModal();
        action(()=>api.library_scan_start(false,10,ids));
        timer=setInterval(update,2000);
    }
    const scanButton=document.createElement("button");
    scanButton.textContent="Analizza";scanButton.type="button";scanButton.dataset.libraryTool="analyze";
    scanButton.title="Analizza i brani selezionati oppure tutta la libreria";scanButton.onclick=()=>libraryScanDialog();
    scanButton.style.cssText="flex:0 0 auto;white-space:nowrap;color:#d4aa70;border-color:#d4aa70";
    el("search").insertAdjacentElement("afterend",scanButton);
    let enrichmentState=null,enrichmentRevision=null,pollingEnrichment=false;
    const enrichmentButton=document.createElement("button");
    enrichmentButton.textContent="Completamento automatico";
    enrichmentButton.title="Stato e configurazione del completamento in background";
    enrichmentButton.onclick=()=>discogsSettings();
    function renderEnrichment(state){
        enrichmentState=state;
        const stage={cover:"Copertina locale",audio:"Analisi audio",web:"Ricerca web",musicbrainz:"MusicBrainz",coverart:"Cover Art Archive",itunes:"iTunes",ai:"AI libreria",ai_import:"AI nuovi brani"};
        const counts=state.counts||{};
        const waiting=state.online&&state.retry_seconds>0;
        const waitingIT=state.itunes&&state.itunes_retry_seconds>0;
        const waitingCover=state.coverart&&state.coverart_retry_seconds>0;
        const suspended=state.suspended_sources||{};
        const hasSuspended=!!((state.online&&suspended.musicbrainz)||(state.itunes&&suspended.itunes)||(state.coverart&&suspended.coverart));
        enrichmentButton.textContent=state.paused?"Completamento in pausa":state.current?"Completamento · "+stage[state.current.stage]:waiting||waitingIT||waitingCover?"Completamento · attesa rete":hasSuspended?"Completamento · fonti sospese":"Completamento automatico";
        enrichmentButton.title=(counts.updated||0)+" operazioni riuscite · "+(counts.no_match||0)+" senza dati · "+(counts.error||0)+" errori";
        const dialog=document.querySelector('[data-library-dialog="discogs"]');
        if(!dialog)return;
        const status=dialog.querySelector("[data-enrichment-status]");
        if(!status)return;
        status.textContent=(state.paused?"In pausa":state.current?stage[state.current.stage]+": "+state.current.title:waiting||waitingIT||waitingCover?"Fonte online in attesa di rete":hasSuspended?"Fonti non raggiungibili sospese; riprova quando vuoi":"In attesa di nuovi brani")+
            " · "+(counts.updated||0)+" operazioni riuscite · "+(counts.no_match||0)+" senza dati · "+(counts.error||0)+" errori sui brani"+
            (state.audio_available?"":" · Motori audio non disponibili");
        const summary=dialog.querySelector("[data-enrichment-summary]");
        if(summary){
            const stages=state.stages||{};
            summary.textContent=Object.entries(stage).map(([key,name])=>{
                if(key==="web"){const w=state.web||{};return name+": "+(w.searched||0)+" brani cercati, "+(w.pending_count||0)+" da verificare";}
                if(key==="ai_import"){const a=state.import_ai||{};return name+": "+(a.processed||0)+" tentativi autorizzati";}
                const values=stages[key]||{};
                return name+": "+(values.updated||0)+" riuscite, "+(values.no_match||0)+" senza dati, "+(values.error||0)+" errori";
            }).join(" | ");
        }
        const network=dialog.querySelector("[data-enrichment-network]");
        if(network)network.textContent="MusicBrainz: "+(!state.online?"disattivato":suspended.musicbrainz?"Sospesa: "+suspended.musicbrainz:waiting?(state.message||"Rete non disponibile")+" Nuovo tentativo tra "+state.retry_seconds+" s.":state.message||"attivo")+
            (state.network_failures?" · "+state.network_failures+" problemi di connessione nella sessione":"")+
            (state.track_error?" · Ultimo errore su brano: "+state.track_error:"");
        const itunesNetwork=dialog.querySelector("[data-enrichment-itunes]");
        if(itunesNetwork)itunesNetwork.textContent="iTunes: "+(!state.itunes?"disattivato":suspended.itunes?"Sospesa: "+suspended.itunes:waitingIT?(state.itunes_message||"Rete non disponibile")+" Nuovo tentativo tra "+state.itunes_retry_seconds+" s.":state.itunes_message||"attivo")+(state.itunes_failures?" · "+state.itunes_failures+" problemi di connessione nella sessione":"");
        dialog.querySelector("[data-itunes-toggle]").textContent=state.itunes?"Disattiva iTunes":"Attiva iTunes";
        const coverNetwork=dialog.querySelector("[data-enrichment-coverart]");
        if(coverNetwork)coverNetwork.textContent="Cover Art Archive: "+(!state.coverart?"disattivato":suspended.coverart?"Sospesa: "+suspended.coverart:waitingCover?(state.coverart_message||"Rete non disponibile")+" Nuovo tentativo tra "+state.coverart_retry_seconds+" s.":state.coverart_message||"attivo")+(state.coverart_failures?" · "+state.coverart_failures+" problemi di connessione nella sessione":"");
        dialog.querySelector("[data-coverart-toggle]").textContent=state.coverart?"Disattiva copertine online":"Attiva copertine online";
        dialog.querySelector("[data-online-toggle]").textContent=state.online?"Disattiva MusicBrainz":"Attiva MusicBrainz";
        dialog.querySelector("[data-pause-toggle]").textContent=state.paused?"Riprendi":"Metti in pausa";
        const a=state.import_ai||{};
        const importStatus=dialog.querySelector("[data-import-ai-status]");
        const importToggle=dialog.querySelector("[data-import-ai-toggle]");
        const importMore=dialog.querySelector("[data-import-ai-more]");
        if(importStatus)importStatus.textContent="AI nuovi brani: "+(!a.enabled?"disattivata":a.deferred||"attiva")+
            " · "+(a.queued||0)+" in coda · "+(a.remaining||0)+" richieste disponibili nel lotto.";
        if(importToggle)importToggle.textContent=a.enabled?"Disattiva AI nuovi brani":"Attiva AI nuovi brani";
        if(importMore)importMore.hidden=!a.enabled||(!a.deferred&&a.remaining>0);
        const importReview=dialog.querySelector("[data-import-ai-review]");
        if(importReview){
            const key=JSON.stringify(a.review||[]);
            if(importReview.dataset.key!==key){
                importReview.dataset.key=key;importReview.replaceChildren();
                if(a.review?.length){
                    const heading=document.createElement("h4");heading.textContent="Risultati AI dei nuovi brani";importReview.append(heading);
                    for(const item of a.review){
                        const p=document.createElement("p");p.append(document.createTextNode(item.title+" · "+item.conflicts+" incongruenze, "+item.proposals+" proposte "));
                        const b=document.createElement("button");b.textContent="Apri risultati AI";b.onclick=()=>{dialog.close();webLookup(item.id);};p.append(b);importReview.append(p);
                    }
                }
            }
        }
    }
    async function pollEnrichment(){
        if(pollingEnrichment)return;
        pollingEnrichment=true;
        try{
            const state=await api.library_enrichment_status();
            renderEnrichment(state);
            if(enrichmentRevision===null)enrichmentRevision=state.revision;
            if(state.revision!==enrichmentRevision&&!importing&&!document.querySelector("dialog[open]")&&selection.size<=1){
                await refreshFilterOptions();await refresh(selected);enrichmentRevision=state.revision;
            }
        }catch(e){console.error("Completamento automatico:",e);}
        finally{pollingEnrichment=false;}
    }
    function discogsSettings(){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;border-radius:8px;padding:24px;max-width:90vw";
        dialog.dataset.libraryDialog="discogs";
        const title=document.createElement("h3");title.textContent="Impostazioni";
        const token=document.createElement("input");token.type="password";token.placeholder="Personal Access Token";token.autocomplete="off";token.setAttribute("aria-label","Token Discogs");
        const remember=document.createElement("input");remember.type="checkbox";
        const label=document.createElement("label");label.append(remember,document.createTextNode(" Ricorda su questo PC"));
        const status=document.createElement("p");status.setAttribute("role","status");
        const controls=document.createElement("div");controls.className="actions";
        let busy=false,state={configured:false,verified:false,remembered:false};
        const ids=[...selection];
        const action=(name,fn,enabled=()=>true)=>{
            const b=document.createElement("button");b.textContent=name;b.enabledWhen=enabled;
            b.onclick=async()=>{
                if(busy)return;busy=true;renderButtons();status.textContent="Operazione in corso…";
                try{await fn();if(dialog.open)await update();}
                catch(e){try{state=await api.discogs_status();}catch(_){}status.textContent=e.message;}
                finally{token.value="";busy=false;renderButtons();}
            };
            controls.append(b);return b;
        };
        function renderButtons(){for(const x of controls.children)x.disabled=busy||!x.enabledWhen();}
        async function update(){
            state=await api.discogs_status();
            status.textContent=state.verified?"Connessione verificata":state.configured?"Token configurato (connessione non verificata)":"Discogs non configurato";
            renderButtons();
        }
        action("Configura",()=>api.discogs_configure(token.value,remember.checked));
        action("Verifica connessione",()=>api.discogs_verify(),()=>state.configured);
        action("Ripristina credenziali",()=>api.discogs_restore(),()=>state.remembered&&!state.configured);
        action("Disconnetti",()=>api.discogs_disconnect(),()=>state.configured||state.remembered);
        const autoWeb=document.createElement("button");autoWeb.textContent="Ricerca web automatica";autoWeb.onclick=()=>{dialog.close();webQueueSettings();};
        const webButton=document.createElement("button");webButton.textContent="Ricerca web (1 brano)";webButton.disabled=ids.length!==1;webButton.title="Seleziona un brano per provare la nuova fonte";webButton.onclick=()=>{dialog.close();webLookup(ids[0]);};
        const recover=action("Recupera metadati ("+ids.length+")",async()=>{
            dialog.close();
            try{await discogsRecover(ids);}catch(e){alert("Recupero Discogs non riuscito: "+e.message);}
        },()=>state.verified&&ids.length>0);
        recover.title=ids.length?"Confronta le release e conferma i campi per ogni brano":"Seleziona uno o più brani nella libreria";
        const hint=document.createElement("p");hint.textContent=ids.length?"Conferma i campi da aggiornare per ogni brano.":"Per recuperare metadati seleziona uno o più brani nella libreria, poi riapri queste impostazioni.";
        renderButtons();
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>dialog.close();
        const autoTitle=document.createElement("h3");autoTitle.textContent="Completamento automatico della libreria";
        const autoExplanation=document.createElement("p");autoExplanation.textContent="Copertine locali e BPM/tonalità mancanti vengono elaborati in background. MusicBrainz ricerca release, etichetta e anno. Il catalogo iTunes è una fonte alternativa per release e anno, senza account. Cover Art Archive cerca la copertina frontale della release esatta identificata tramite MusicBrainz e ne salva una miniatura nella libreria locale. Le fonti online facoltative inviano artista e titolo; non scaricano audio.";
        const autoStatus=document.createElement("p");autoStatus.dataset.enrichmentStatus="";autoStatus.setAttribute("role","status");
        const autoSummary=document.createElement("p");autoSummary.dataset.enrichmentSummary="";
        const networkStatus=document.createElement("p");networkStatus.dataset.enrichmentNetwork="";
        const itunesStatus=document.createElement("p");itunesStatus.dataset.enrichmentItunes="";
        const coverStatus=document.createElement("p");coverStatus.dataset.enrichmentCoverart="";
        const importAIStatus=document.createElement("p");importAIStatus.dataset.importAiStatus="";importAIStatus.setAttribute("role","status");
        const importAIReview=document.createElement("div");importAIReview.dataset.importAiReview="";
        const verifyStatus=document.createElement("p");verifyStatus.setAttribute("role","status");
        const autoControls=document.createElement("div");autoControls.className="actions";
        const online=document.createElement("button"),pause=document.createElement("button"),retry=document.createElement("button"),verifyMB=document.createElement("button"),itunes=document.createElement("button"),verifyIT=document.createElement("button"),coverart=document.createElement("button"),verifyCover=document.createElement("button");
        coverart.dataset.coverartToggle="";coverart.textContent="Attiva copertine online";
        verifyCover.textContent="Verifica Cover Art Archive";
        verifyCover.onclick=async()=>{
            verifyCover.disabled=true;verifyStatus.textContent="Verifica Cover Art Archive in corso…";
            try{const response=await api.library_enrichment_verify("coverart");verifyStatus.textContent=response.message;await pollEnrichment();}
            catch(e){verifyStatus.textContent=e.message;}
            finally{verifyCover.disabled=false;}
        };
        itunes.dataset.itunesToggle="";itunes.textContent="Attiva iTunes";
        verifyIT.textContent="Verifica iTunes";
        verifyIT.onclick=async()=>{
            verifyIT.disabled=true;verifyStatus.textContent="Verifica iTunes in corso…";
            try{const response=await api.library_enrichment_verify("itunes");verifyStatus.textContent=response.message;await pollEnrichment();}
            catch(e){verifyStatus.textContent=e.message;}
            finally{verifyIT.disabled=false;}
        };
        verifyMB.textContent="Verifica MusicBrainz";
        verifyMB.onclick=async()=>{
            verifyMB.disabled=true;verifyStatus.textContent="Verifica in corso…";
            try{const response=await api.library_enrichment_verify();verifyStatus.textContent=response.message;await pollEnrichment();}
            catch(e){verifyStatus.textContent=e.message;}
            finally{verifyMB.disabled=false;}
        };
        online.dataset.onlineToggle="";online.textContent="Attiva MusicBrainz";pause.dataset.pauseToggle="";pause.textContent="Metti in pausa";retry.textContent="Riprova dati mancanti";
        const changeAuto=async(paused,enabled,retryAll=false,itunesEnabled=null,coverEnabled=null)=>{
            for(const b of autoControls.children)b.disabled=true;
            try{renderEnrichment(await api.library_enrichment_configure(paused,enabled,retryAll,itunesEnabled,coverEnabled));}
            catch(e){autoStatus.textContent=e.message;}
            finally{for(const b of autoControls.children)b.disabled=false;}
        };
        online.onclick=()=>changeAuto(null,!enrichmentState?.online);
        pause.onclick=()=>changeAuto(!enrichmentState?.paused,null);
        retry.onclick=()=>changeAuto(null,null,true);
        itunes.onclick=()=>changeAuto(null,null,false,!enrichmentState?.itunes);
        autoControls.style.flexWrap="wrap";
        coverart.onclick=()=>changeAuto(null,null,false,null,!enrichmentState?.coverart);
        autoControls.append(online,verifyMB,itunes,verifyIT,coverart,verifyCover,pause,retry);
        const importAIHelp=document.createElement("p");importAIHelp.textContent="L’AI sui nuovi brani è facoltativa e valida solo per questa sessione. Ogni attivazione autorizza al massimo 10 ricerche; dopo il limite i brani restano in coda. Disattivandola svuoti la coda, senza eliminare dati già salvati.";
        const importAIControls=document.createElement("div");importAIControls.className="actions";importAIControls.style.flexWrap="wrap";
        const importToggle=document.createElement("button");importToggle.dataset.importAiToggle="";importToggle.textContent="Attiva AI nuovi brani";
        const importMore=document.createElement("button");importMore.dataset.importAiMore="";importMore.textContent="Autorizza altre 10 richieste";importMore.hidden=true;
        async function changeImportAI(enabled){
            importToggle.disabled=importMore.disabled=true;
            try{renderEnrichment(await api.library_import_ai_configure(enabled));}
            catch(e){importAIStatus.textContent=e.message;}
            finally{importToggle.disabled=importMore.disabled=false;}
        }
        importToggle.onclick=()=>changeImportAI(!enrichmentState?.import_ai?.enabled);
        importMore.onclick=()=>changeImportAI(true);
        importAIControls.append(importToggle,importMore);
        const instructions=document.createElement("p");instructions.textContent="Per completare i dati dei brani usa Analizza dalla Home. Le fonti precedenti sono opzionali.";
        function group(name,...nodes){
            const details=document.createElement("details"),summary=document.createElement("summary");
            summary.textContent=name;details.append(summary,...nodes);details.style.margin="12px 0";return details;
        }
        dialog.append(title,instructions,autoStatus,autoSummary,
            group("Completamento in background",autoExplanation,networkStatus,itunesStatus,coverStatus,autoControls,verifyStatus),
            group("Discogs (opzionale)",token,document.createElement("br"),label,status,controls,hint),
            group("Ricerca web e AI avanzate",webButton,autoWeb,importAIHelp,importAIStatus,importAIControls,importAIReview),close);
        dialog.style.maxHeight="85vh";dialog.style.overflow="auto";
        if(enrichmentState)renderEnrichment(enrichmentState);
        dialog.addEventListener("close",()=>{token.value="";dialog.remove();},{once:true});
        document.body.append(dialog);dialog.showModal();update().catch(e=>status.textContent=e.message);
        if(enrichmentState)renderEnrichment(enrichmentState);else pollEnrichment();
    }
    // The static design groups three SVGs inside a span and appends fake window controls.
    // Bind individual semantic buttons after the real bridge starts.
    function openHeaderFilters(){
        const dialog=document.createElement("dialog");dialog.dataset.libraryDialog="filters";
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:24px;max-width:90vw";
        const title=document.createElement("h3");title.textContent="Filtri avanzati";
        const row=document.createElement("p"), label=document.createElement("label");
        label.textContent="Valutazione ";
        const rating=document.createElement("select");
        for(const [value,name] of [["","Tutte"],["5","5 stelle"],["4","4 stelle"],["3","3 stelle"],["2","2 stelle"],["1","1 stella"],["0","Non valutati"]]){
            const option=document.createElement("option");option.value=value;option.textContent=name;rating.append(option);
        }
        const activeRating=sectionFilters.rating??filters.rating;
        rating.value=activeRating===undefined?"":String(activeRating);
        label.append(rating);row.append(label);
        const action=(name,fn)=>{const b=document.createElement("button");b.textContent=name;b.onclick=()=>{dialog.close();fn();};return b;};
        const apply=action("Applica",()=>{
            if(rating.value==="")delete filters.rating;else filters.rating=Number(rating.value);
            delete sectionFilters.rating;
            selects[6].selectedIndex=rating.value===""?0:Number(rating.value)+1;
            offset=0;refresh();
        });
        const clear=action("Azzera filtri",()=>{
            filters={};sectionFilters={};sidebarSection=null;offset=0;
            el("search").value="";for(const select of selects)select.selectedIndex=0;
            selects[2].options[0].textContent="BPM";navButtons.forEach((b,i)=>b.classList.toggle("active",i===0));
            refresh();
        });
        dialog.append(title,row,apply,action("Intervallo BPM",openBpmFilter),clear,action("Chiudi",()=>{}));
        dialog.addEventListener("close",()=>dialog.remove(),{once:true});
        document.body.append(dialog);dialog.showModal();
    }
    const headerTools=document.querySelector("header > .header-tools");
    if(headerTools){
        const icons=[...headerTools.querySelectorAll("svg")];
        headerTools.replaceChildren();
        const actions=[
            ["filters","Filtri avanzati",openHeaderFilters],
            ["storage","Cartelle monitorate",()=>monitorButton.click()],
            ["settings","Impostazioni",discogsSettings]
        ];
        actions.forEach(([key,label,fn],i)=>{
            const button=document.createElement("button");button.type="button";button.dataset.libraryTool=key;
            button.title=label;button.setAttribute("aria-label",label);button.onclick=fn;
            if(icons[i])button.append(icons[i]);else button.textContent=label;
            headerTools.append(button);
        });
    }
    document.querySelector("header > .window-controls")?.remove();
    const nativeStyle=document.createElement("style");
    nativeStyle.textContent=`
        .header-tools button{border:0;background:transparent;padding:4px;display:grid;place-items:center;color:#b8c9ca;border-radius:5px}
        .header-tools button:hover,.header-tools button:focus-visible{background:#20383e;color:#d4aa70;outline:1px solid #d4aa70}
        .header-tools button svg{width:20px;height:20px;pointer-events:none}
        ::-webkit-scrollbar{width:9px;height:9px}
        ::-webkit-scrollbar-track,::-webkit-scrollbar-corner{background:#14282d}
        ::-webkit-scrollbar-thumb{background:#456067;border:2px solid #14282d;border-radius:8px}
        ::-webkit-scrollbar-thumb:hover{background:#d4aa70}
        .toolbar{flex-wrap:wrap;align-items:center}
        .toolbar select{flex:0 0 auto;max-width:220px}
        #lists details{margin:4px 0}
        #lists summary{cursor:pointer;padding:7px 12px;color:#d4aa70}
        #lists details button{width:100%;padding-left:22px;gap:6px;justify-content:flex-start}
    `;
    document.head.append(nativeStyle);
    let searchTimer;
    el("search").oninput=()=>{offset=0;++generation;clearTimeout(searchTimer);searchTimer=setTimeout(refresh,180);};
    const keys=[null,"title","artist","album","label","genre","bpm","key",null,"rating","year"];
    el("head").querySelectorAll("th").forEach((th,i)=>{if(keys[i])th.onclick=()=>{descending=sort===keys[i]?!descending:false;sort=keys[i];offset=0;refresh();};});
    document.querySelectorAll("[data-mode]").forEach(b => b.onclick = () => {
        const mode = b.dataset.mode;
        const changingUnit = sidebarSection || document.body.classList.contains("immersive") !== (mode === "immersive");
        if (changingUnit) offset = 0;
        sidebarSection = null;
        setMode(mode);
        refresh();
        const request = generation;
        api.library_mode(mode).catch(e => { if (request === generation) el("count").textContent = e.message; });
    });
    const selects=el("filters").querySelectorAll("select");
    async function populate(index, section, field) {
        try {
            const result=await api.library_groups(section,"",100,0);
            const retained=selects[index].value;
            selects[index].options.length=1;
            for(const item of result.items){
                const value=item[field];
                if(value===null || value===undefined || value==="") continue;
                const option=document.createElement("option");option.value=String(value);option.textContent=String(value);selects[index].append(option);
            }
            if(retained && !Array.from(selects[index].options).some(o=>o.value===retained)){
                const option=document.createElement("option");option.value=retained;option.textContent=retained;selects[index].append(option);
            }
            selects[index].value=retained;
            selects[index].onchange=()=>{delete sectionFilters[field];if(selects[index].selectedIndex)filters[field]=field==="year"?Number(selects[index].value):selects[index].value;else delete filters[field];offset=0;refresh();};
        }catch(e){el("count").textContent=e.message;}
    }
    async function refreshFilterOptions(){await Promise.all([populate(1,"genre","genre"),populate(4,"label","label"),populate(5,"year","year")]);}
    refreshFilterOptions();
    for(const [index,field,values] of [[3,"key",Array.from({length:24},(_,i)=>String(Math.floor(i/2)+1)+(i%2?"B":"A"))],[6,"rating",[0,1,2,3,4,5]]]){
        for(const value of values){const o=document.createElement("option");o.value=String(value);o.textContent=String(value);selects[index].append(o);}
        selects[index].onchange=()=>{delete sectionFilters[field];if(selects[index].selectedIndex)filters[field]=field==="rating"?Number(selects[index].value):selects[index].value;else delete filters[field];offset=0;refresh();};
    }
    selects[7].onmousedown=e=>{e.preventDefault();openHeaderFilters();};
    selects[7].onkeydown=e=>{if(["Enter"," ","ArrowDown"].includes(e.key)){e.preventDefault();openHeaderFilters();}};
    const bpmFilter=selects[2];
    bpmFilter.onmousedown=e=>{e.preventDefault();openBpmFilter();};
    bpmFilter.onkeydown=e=>{if(["Enter"," ","ArrowDown"].includes(e.key)){e.preventDefault();openBpmFilter();}};
    function openBpmFilter(){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:24px";
        const fields=["bpm_min","bpm_max"].map((key,i)=>{
            const label=document.createElement("label"),input=document.createElement("input");
            input.type="text";input.inputMode="decimal";input.placeholder="Nessun limite";input.value=filters[key]??"";
            label.append(document.createTextNode(i?"A BPM ":"Da BPM "),input);dialog.append(label,document.createElement("br"));return input;
        });
        const status=document.createElement("p"),apply=document.createElement("button"),close=document.createElement("button");
        apply.textContent="Applica";close.textContent="Annulla";close.onclick=()=>dialog.close();
        apply.onclick=()=>{
            try{
                const [lo,hi]=fields.map(x=>readBpm(x.value));
                if(lo!==null&&hi!==null&&lo>hi)throw Error("Il minimo supera il massimo");
                delete filters.bpm_min;delete filters.bpm_max;delete filters.bpm_before;
                if(lo!==null)filters.bpm_min=lo;if(hi!==null)filters.bpm_max=hi;
                bpmFilter.options[0].textContent=lo===null&&hi===null?"BPM":(lo??"—")+" – "+(hi??"—")+" BPM";
                offset=0;dialog.close();refresh();
            }catch(e){status.textContent=e.message;}
        };
        dialog.append(status,apply,close);dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
    }
    const pagination=document.createElement("span");
    const previous=document.createElement("button"), next=document.createElement("button");
    previous.textContent="‹";next.textContent="›";previous.title="Pagina precedente";next.title="Pagina successiva";
    previous.onclick=()=>{if(offset>0){offset=Math.max(0,offset-pageSize);refresh();}};
    next.onclick=()=>{if(offset+pageSize<total){offset+=pageSize;refresh();}};
    pagination.append(previous,next);el("count").after(pagination);
    const navButtons=el("nav").querySelectorAll("button");
    const sections=[null,"artist","release",null,"label","genre","year"];
    navButtons.forEach((button, index) => {
        button.disabled = false;
        button.removeAttribute("title");
        button.onclick = () => {
            sectionFilters = {};
            sidebarSection = sections[index];
            offset = 0;
            navButtons.forEach(b => b.classList.toggle("active", b === button));
            if (sidebarSection) setMode("hybrid");
            refresh();
        };
    });
    for(const button of el("lists").querySelectorAll("button")){
        if(button.textContent.trim().toLowerCase().startsWith("preferiti")){
            button.disabled=false;button.removeAttribute("title");
            button.oncontextmenu=e=>{e.preventDefault();exportPlaylist("favorites");};
            button.onclick=()=>{sectionFilters={favorite:1};sidebarSection=null;offset=0;sort="artist";descending=false;setMode("hybrid");refresh();};
            continue;
        }
        const tag=button.textContent.trim().toLowerCase().match(/^(revelation|timeless)\b/)?.[1];
        if(!tag)continue;
        button.oncontextmenu=e=>{e.preventDefault();exportPlaylist(tag);};
        button.disabled=false;button.removeAttribute("title");
        button.onclick=()=>{
            sectionFilters={[tag]:true};sidebarSection=null;offset=0;
            sort=tag+"_assigned";descending=true;setMode("hybrid");refresh();
        };
    }
    const episodeNames={fragmentation:"Fragmentation",dj:"DJ Set",radio:"Radio Shows"};
    const episodeTime=seconds=>[Math.floor(seconds/3600),Math.floor(seconds/60)%60,Math.floor(seconds)%60].map(n=>String(n).padStart(2,"0")).join(":");
    for(const [kind,name] of Object.entries(episodeNames)){
        let button=[...el("lists").querySelectorAll("button")].find(b=>b.textContent.trim().toLowerCase().includes(name.toLowerCase()));
        if(!button){button=document.createElement("button");button.textContent=name;el("lists").append(button);}
        button.disabled=false;button.removeAttribute("title");button.onclick=()=>episodeArchive(kind);
    }
    function episodeArchive(kind){
        const dialog=document.createElement("dialog");dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:24px;width:min(820px,90vw);max-height:85vh;overflow:auto";
        const heading=document.createElement("h3");heading.textContent=episodeNames[kind];
        const controls=document.createElement("div");controls.className="actions";controls.style.flexWrap="wrap";
        const status=document.createElement("p");status.setAttribute("role","status");status.style.whiteSpace="pre-line";
        const search=document.createElement("input");search.type="search";search.placeholder="Cerca nell’archivio…";search.style.width="100%";
        const list=document.createElement("div"),panel=document.createElement("div");
        const linkId=selection.size===1?[...selection][0]:null;
        const linkName=visibleTracks.find(t=>t.id===linkId);
        let busy=false,entries=[];
        async function run(fn){if(busy)return;busy=true;dialog.querySelectorAll("button").forEach(b=>b.disabled=true);status.textContent="Operazione in corso…";
            try{await fn();}catch(e){status.textContent=e.message;}finally{busy=false;dialog.querySelectorAll("button").forEach(b=>b.disabled=b.dataset.unavailable==="true");}}
        function button(parent,label,fn,disabled=false){const b=document.createElement("button");b.textContent=label;b.disabled=disabled;b.dataset.unavailable=String(disabled);b.onclick=()=>run(fn);parent.append(b);return b;}
        function drawList(){
            list.replaceChildren();const q=search.value.trim().toLowerCase();const found=entries.filter(e=>(e.title+" "+e.artist).toLowerCase().includes(q));
            for(const e of found){const row=document.createElement("p");button(row,[e.title,e.artist].filter(Boolean).join(" — ")+" · "+episodeTime(e.duration)+(e.available?"":" · Non disponibile"),()=>show(e.id));list.append(row);}
            if(!found.length)list.textContent="Nessun episodio nell’archivio.";
        }
        async function reload(){entries=await api.library_episode("list",[kind]);drawList();status.textContent=entries.length+" elementi nell’archivio.";}
        async function playAt(e,time){
            const track={id:"episode:"+e.id,title:e.title,artist:e.artist,available:e.available};
            if(playbackId!==track.id){await playTrack(track);if(playbackId!==track.id)throw Error("Riproduzione non disponibile.");}
            let state=await api.library_playback_status();
            for(let i=0;i<30&&state.track_id===track.id&&(!state.seekable||state.pending);i++){await new Promise(r=>setTimeout(r,200));state=await api.library_playback_status();}
            if(state.track_id!==track.id)throw Error("Riproduzione cambiata.");
            if(state.error)throw Error(state.error);
            if(time!==null){if(!state.seekable||time*1000>=state.duration)throw Error("Timestamp non raggiungibile nel file audio.");renderPlayback(await api.library_playback_seek(time*1000));state=await api.library_playback_status();}
            if(!state.playing&&!state.pending)renderPlayback(await api.library_playback_toggle());
            status.textContent="In riproduzione: "+e.title+(time!==null?" · "+formatTime(time*1000):"");
        }
        async function show(id){
            const e=await api.library_episode("details",[id]);panel.replaceChildren();
            const title=document.createElement("h3");title.textContent=[e.title,e.artist].filter(Boolean).join(" — ");panel.append(document.createElement("hr"),title);
            if(e.has_cover){const image=document.createElement("img");image.alt="Grafica originale dell’episodio";image.style.cssText="width:140px;max-width:100%;height:auto;border-radius:4px";panel.append(image);const data=await api.library_artwork("episode:"+id);if(data?.startsWith("data:image/png;base64,"))image.src=data;}
            const actions=document.createElement("div");actions.className="actions";actions.style.flexWrap="wrap";
            button(actions,"Riproduci",()=>playAt(e,null),!e.available);
            if(kind==="fragmentation")button(actions,"Esporta .frepisode per Mobile…",async()=>{const path=await api.library_episode_pick("export",e.number);if(!path){status.textContent="Operazione annullata.";return;}const r=await api.library_episode("export",[e.id,path]);status.textContent="Pacchetto pronto per Mobile:\n"+r.path;},!e.available);
            if(kind!=="fragmentation")button(actions,"Modifica dati e tracklist…",()=>editGeneric(e));
            button(actions,"Rimuovi dall’archivio",async()=>{if(!confirm("Rimuovere questo elemento dall’archivio? I file audio originali non verranno cancellati.")){status.textContent="Operazione annullata.";return;}if(playbackId==="episode:"+id)throw Error("Arresta la riproduzione selezionando prima un altro brano.");await api.library_episode("remove",[id]);panel.replaceChildren();await reload();});
            panel.append(actions);
            const chapters=document.createElement("div");
            if(!e.chapters.length)chapters.textContent="Nessuna tracklist con timestamp.";
            for(const c of e.chapters){
                const row=document.createElement("p");button(row,c.label+" · "+c.name,()=>playAt(e,c.t),!e.available);
                if(c.track_id){const linked=document.createElement("span");linked.textContent=" · Associato: "+[c.linked_artist,c.linked_title].filter(Boolean).join(" — ")+" ";row.append(linked);button(row,"Scollega",async()=>{await api.library_episode("link",[id,c.t,null]);await show(id);});}
                else if(linkId&&linkName)button(row,"Associa brano selezionato",async()=>{if(confirm("Associare "+linkName.artist+" — "+linkName.title+" a "+c.name+"?")){await api.library_episode("link",[id,c.t,linkId]);await show(id);}});
                chapters.append(row);
            }
            panel.append(chapters);status.textContent=e.available?"Tracklist: "+e.chapters.length+" brani":"Audio non disponibile: reimporta il file o l’episodio originale.";
        }
        function genericForm(path,existing=null){
            panel.replaceChildren();const title=document.createElement("input"),artist=document.createElement("input"),raw=document.createElement("textarea");
            title.placeholder="Titolo del set o radio show";title.value=existing?existing.title:path.split(/[\\/]/).pop().replace(/\.[^.]+$/,"");title.maxLength=512;artist.placeholder="Artista / DJ";artist.maxLength=512;artist.value=existing?.artist||"";raw.placeholder="Tracklist facoltativa, una riga per brano: 00:00:00 Artista – Titolo";raw.rows=8;raw.value=existing?existing.chapters.map(c=>c.label+" "+c.name).join("\n"):"";raw.style.width="100%";
            for(const input of [title,artist,raw]){input.style.display="block";input.style.width="100%";panel.append(input);}
            button(panel,"Salva nell’archivio",async()=>{if(!title.value.trim())throw Error("Inserisci il titolo.");if(existing){await api.library_episode("update",[existing.id,title.value,artist.value,raw.value]);await reload();await show(existing.id);}else{const r=await api.library_episode("add",[kind,path,title.value,artist.value,raw.value]);await reload();await show(r.id);}});status.textContent="Inserisci i dati del set. Il file originale resta nella sua posizione.";
        }
        function editGeneric(e){genericForm(e.audio_path,e);}
        async function addGeneric(){
            const path=await api.library_episode_pick("audio");if(!path){status.textContent="Operazione annullata.";return;}genericForm(path);
        }
        if(kind==="fragmentation")button(controls,"Importa .frepisode…",async()=>{const path=await api.library_episode_pick("import");if(!path){status.textContent="Operazione annullata.";return;}const r=await api.library_episode("import",[path]);await reload();await show(r.id);status.textContent=(r.updated?"Episodio aggiornato: ":"Episodio importato: ")+r.number+" · "+r.chapters+" brani";});
        else button(controls,"Aggiungi file audio…",addGeneric);
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>dialog.close();controls.append(close);
        search.oninput=drawList;dialog.append(heading,controls,search,status,list,panel);dialog.addEventListener("close",()=>dialog.remove(),{once:true});dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault();});document.body.append(dialog);dialog.showModal();run(reload);
    }
    const ratingSection=document.createElement("details");
    ratingSection.id="rating-playlists";
    const ratingTitle=document.createElement("summary");ratingTitle.textContent="Valutazioni";
    ratingSection.append(ratingTitle);
    for(const rating of [5,4,3,2,1,0]){
        const button=document.createElement("button");button.dataset.ratingPlaylist=String(rating);
        button.textContent="★".repeat(rating)+"☆".repeat(5-rating)+"  "+(rating===0?"Non valutati":rating===1?"1 stella":rating+" stelle");
        button.onclick=()=>{
            filters={};sectionFilters={rating};sidebarSection=null;offset=0;sort="artist";descending=false;
            el("search").value="";for(const select of selects)select.selectedIndex=0;
            selects[2].options[0].textContent="BPM";
            ratingSection.querySelectorAll("button").forEach(b=>b.classList.toggle("active",b===button));
            navButtons.forEach(b=>b.classList.remove("active"));setMode("hybrid");refresh();
        };
        ratingSection.append(button);
    }
    el("lists").append(ratingSection);
    // Manual playlist management uses the existing sidebar and temporary dialogs.
    const createPlaylist=document.createElement("button");
    createPlaylist.textContent="+ Nuova playlist";
    createPlaylist.onclick=async()=>{
        const name=prompt("Nome playlist");if(name===null)return;
        try{await api.library_playlist_edit("create",[name]);await reloadManualPlaylists();}catch(e){el("count").textContent=e.message;}
    };
    el("lists").append(createPlaylist);
    const mobileExport=document.createElement("button");
    mobileExport.textContent="Esporta per Mobile";
    mobileExport.onclick=async()=>{
        const ids=selection.size?[...selection]:null;
        if(!confirm(ids?"Esportare "+ids.length+" brani selezionati per l’iPhone?":"Esportare tutti i brani disponibili per l’iPhone?"))return;
        try{
            const destination=await api.library_pick_mobile_destination();
            if(!destination)return;
            mobileExport.disabled=true;
            mobileExport.textContent="Esportazione Mobile…";
            const result=await api.library_export_mobile(destination,ids);
            alert("Brani esportati: "+result.exported+" · Playlist: "+result.playlists+" · Esclusi: "+result.skipped);
        }catch(e){alert("Esportazione Mobile non riuscita: "+e.message);}
        finally{mobileExport.disabled=false;mobileExport.textContent="Esporta per Mobile";}
    };
    el("lists").append(mobileExport);

    async function reloadManualPlaylists(){
        try{
            const entries=await api.library_playlists();
            el("lists").querySelectorAll("[data-manual-playlist]").forEach(b=>b.remove());
            for(const entry of entries){
                const button=document.createElement("button");button.dataset.manualPlaylist=entry.id;
                button.textContent=entry.name+" · "+entry.count;
                button.onclick=()=>openManualPlaylist(entry);
                el("lists").insertBefore(button,createPlaylist);
            }
        }catch(e){el("count").textContent=e.message;}
    }
    async function exportPlaylist(kind,id=null){
        try{
            const destination=await api.library_pick_playlist_destination();
            if(!destination)return;
            const relative=confirm("Usare percorsi relativi? OK: relativi · Annulla: assoluti");
            const result=await api.library_export_playlist(kind,id,destination,relative);
            alert("Brani esportati: "+result.exported+" · Esclusi: "+result.skipped);
        }catch(e){alert("Esportazione non riuscita: "+e.message);}
    }
    async function openManualPlaylist(entry){
        try{
            const tracks=await api.library_playlist_edit("details",[entry.id]);
            const ids=tracks.map(t=>t.id);
            const dialog=document.createElement("dialog");dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:20px;max-height:80vh;overflow:auto";
            const heading=document.createElement("h3");heading.textContent=entry.name+" · "+ids.length+" brani";dialog.append(heading);
            const command=(label,fn)=>{const b=document.createElement("button");b.textContent=label;b.onclick=async()=>{try{await fn();}catch(e){el("count").textContent=e.message;}};dialog.append(b);};
            command("Rinomina",async()=>{const name=prompt("Nome playlist",entry.name);if(name===null)return;await api.library_playlist_edit("rename",[entry.id,name]);dialog.close();await reloadManualPlaylists();});
            command("Elimina",async()=>{if(!confirm("Eliminare la playlist senza eliminare i brani?"))return;await api.library_playlist_edit("delete",[entry.id]);dialog.close();await reloadManualPlaylists();});
            command("Aggiungi selezione",async()=>{if(!selection.size)throw Error("Selezionare prima i brani");await api.library_playlist_edit("add",[entry.id,[...selection]]);dialog.close();await reloadManualPlaylists();});
            const order=tracks.map((_,i)=>i);
            const list=document.createElement("ol");
            let dragged=null;
            function renderOrder(){
                list.replaceChildren();
                order.forEach((original,index)=>{
                    const track=tracks[original],row=document.createElement("li");
                    row.draggable=true;row.style.cursor="grab";
                    const label=document.createElement("span");label.textContent=track.artist+" — "+track.title+(track.available?"":" (offline)");row.append(label);
                    row.ondblclick=async()=>{if(!track.available)return;dialog.close();try{await playManualQueue(order.map(i=>tracks[i]),index);}catch(e){el("count").textContent=e.message;}};
                    row.ondragstart=e=>{dragged=index;e.dataTransfer.setData("text/plain",String(index));e.dataTransfer.effectAllowed="move";};
                    row.ondragover=e=>{e.preventDefault();e.dataTransfer.dropEffect="move";};
                    row.ondrop=e=>{e.preventDefault();if(dragged===null)return;const [moved]=order.splice(dragged,1);order.splice(index,0,moved);dragged=null;renderOrder();};
                    row.ondragend=()=>{dragged=null;};
                    for(const delta of [-1,1]){
                        const move=document.createElement("button");move.textContent=delta<0?"↑":"↓";move.disabled=index+delta<0||index+delta>=order.length;
                        move.onclick=()=>{[order[index],order[index+delta]]=[order[index+delta],order[index]];renderOrder();};row.append(move);
                    }
                    const remove=document.createElement("button");remove.textContent="Rimuovi";remove.onclick=async()=>{
                        if(!confirm("Rimuovere il brano dalla playlist?"))return;
                        try{await api.library_playlist_edit("remove",[entry.id,[original],ids]);dialog.close();await reloadManualPlaylists();await openManualPlaylist(entry);}catch(e){el("count").textContent=e.message;}
                    };row.append(remove);list.append(row);
                });
            }
            renderOrder();dialog.append(list);
            command("Esporta M3U8",async()=>{dialog.close();await exportPlaylist("manual",entry.id);});
            command("Riproduci playlist",async()=>{dialog.close();await playManualQueue(order.map(i=>tracks[i]),0);});

            command("Salva ordine",async()=>{await api.library_playlist_edit("reorder",[entry.id,order,ids]);dialog.close();await reloadManualPlaylists();});
            command("Chiudi",()=>dialog.close());
            dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
        }catch(e){el("count").textContent=e.message;}
    }
    reloadManualPlaylists();
    const createCollection=document.createElement("button");
    createCollection.textContent="+ Nuova raccolta";
    createCollection.onclick=async()=>{
        const name=prompt("Nome raccolta");if(name===null)return;
        try{await api.library_collection_edit("create",[name]);await reloadCollections();}catch(e){el("count").textContent=e.message;}
    };
    el("folders").append(createCollection);
    async function reloadCollections(){
        try{
            const entries=await api.library_collections();
            el("folders").querySelectorAll("[data-collection]").forEach(b=>b.remove());
            for(const entry of entries){
                const b=document.createElement("button");b.dataset.collection=entry.id;b.textContent=entry.name+" · "+entry.count;
                b.onclick=()=>openCollection(entry);el("folders").insertBefore(b,createCollection);
            }
        }catch(e){el("count").textContent=e.message;}
    }
    async function openCollection(entry){
        try{
            const members=await api.library_collection_edit("items",[entry.id]);
            const all=await api.library_playlists();
            const included=new Set(members.map(p=>p.id));
            const dialog=document.createElement("dialog");dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:20px;max-height:80vh;overflow:auto";
            const heading=document.createElement("h3");heading.textContent=entry.name;dialog.append(heading);
            const status=document.createElement("p");dialog.append(status);
            const command=(label,fn)=>{const b=document.createElement("button");b.textContent=label;b.onclick=async()=>{try{await fn();}catch(e){status.textContent=e.message;}};dialog.append(b);};
            for(const playlist of all){
                const row=document.createElement("div"),check=document.createElement("input"),label=document.createElement("label");
                check.type="checkbox";check.checked=included.has(playlist.id);
                check.onchange=async()=>{const enabled=check.checked;check.disabled=true;try{await api.library_collection_edit("assign",[entry.id,playlist.id,enabled]);await reloadCollections();}catch(e){check.checked=!enabled;status.textContent=e.message;}finally{check.disabled=false;}};
                label.append(check,document.createTextNode(playlist.name));row.append(label);
                const open=document.createElement("button");open.textContent="Apri";open.onclick=()=>{dialog.close();openManualPlaylist(playlist);};row.append(open);dialog.append(row);
            }
            command("Rinomina",async()=>{const name=prompt("Nome raccolta",entry.name);if(name===null)return;await api.library_collection_edit("rename",[entry.id,name]);dialog.close();await reloadCollections();});
            command("Elimina",async()=>{if(!confirm("Eliminare la raccolta mantenendo le playlist?"))return;await api.library_collection_edit("delete",[entry.id]);dialog.close();await reloadCollections();});
            command("Chiudi",()=>dialog.close());
            dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
        }catch(e){el("count").textContent=e.message;}
    }
    reloadCollections();
    const createSmart=document.createElement("button");
    createSmart.textContent="+ Salva filtri come playlist intelligente";
    createSmart.onclick=async()=>{
        const name=prompt("Nome playlist intelligente");if(name===null)return;
        try{
            const rules={search:el("search").value,filters:{...filters,...sectionFilters},sort,descending};
            await api.library_smart_edit("save",[name,rules]);await reloadSmart();
        }catch(e){el("count").textContent=e.message;}
    };
    el("lists").append(createSmart);
    async function reloadSmart(){
        try{
            const entries=await api.library_smart_playlists();
            el("lists").querySelectorAll("[data-smart-playlist]").forEach(b=>b.remove());
            for(const entry of entries){
                const b=document.createElement("button");b.dataset.smartPlaylist=entry.id;b.textContent="◇ "+entry.name;
                b.onclick=()=>{
                    for(const key of Object.keys(filters))delete filters[key];
                    Object.assign(filters,entry.rules.filters);
                    sectionFilters={};sidebarSection=null;offset=0;
                    el("search").value=entry.rules.search;sort=entry.rules.sort;descending=entry.rules.descending;
                    setMode("hybrid");refresh();
                };
                b.oncontextmenu=async e=>{
                    e.preventDefault();
                    const action=prompt("1: Rinomina · 2: Aggiorna con i filtri correnti · 3: Elimina · 4: Esporta M3U8");
                    try{
                        if(action==="4"){await exportPlaylist("smart",entry.id);return;}
                        if(action==="1"){const name=prompt("Nome",entry.name);if(name!==null)await api.library_smart_edit("save",[name,entry.rules,entry.id]);}
                        if(action==="2"&&confirm("Sostituire le regole della playlist?"))await api.library_smart_edit("save",[entry.name,{search:el("search").value,filters:{...filters,...sectionFilters},sort,descending},entry.id]);
                        if(action==="3"&&confirm("Eliminare la playlist intelligente?"))await api.library_smart_edit("delete",[entry.id]);
                        await reloadSmart();
                    }catch(err){el("count").textContent=err.message;}
                };
                el("lists").insertBefore(b,createSmart);
            }
        }catch(e){el("count").textContent=e.message;}
    }
    reloadSmart();
    const tagFilter=selects[0];
    for(const [value,label] of [["revelation","Revelation"],["timeless","Timeless"],["both","Revelation + Timeless"],["neither","Senza tag"]]){
        const option=document.createElement("option");option.value=value;option.textContent=label;tagFilter.append(option);
    }
    tagFilter.onchange=()=>{
        delete filters.revelation;delete filters.timeless;
        const value=tagFilter.value;
        if(value==="revelation"||value==="both")filters.revelation=true;
        if(value==="timeless"||value==="both")filters.timeless=true;
        if(value==="neither"){filters.revelation=false;filters.timeless=false;}
        offset=0;refresh();
    };
    const importButton = document.createElement("button");
    importButton.textContent = "+ Importa cartella";
    importButton.title = "Le cartelle importate vengono monitorate automaticamente; i singoli file no.";
    el("nav").append(importButton);
    let importing = false;
    async function importFolders(folders) {
        if (importing || !folders.length) return;
        importing = true;
        importButton.disabled = true;
        const totals = {added:0, updated:0, unchanged:0, errors:0, duplicates:0};
        try {
            for (const folder of folders) {
                el("count").textContent = "Importazione in corso…";
                try {
                    const report = await api.library_import_folder(folder);
                    for (const key of ["added","updated","unchanged"]) totals[key] += report[key];
                    totals.errors += report.errors.length;
                    totals.duplicates += report.duplicates.length;
                } catch (e) {
                    totals.errors++;
                    console.error(e);
                }
            }
            sidebarSection = null; sectionFilters = {}; filters = {}; offset = 0;
            el("search").value = "";
            for(const select of selects) select.selectedIndex=0;
            setMode("hybrid");
            await refreshFilterOptions();
            await refresh();
            alert("Importazione completata: " + totals.added + " aggiunti, " +
                totals.updated + " aggiornati, " + totals.unchanged + " invariati, " +
                totals.errors + " errori, " + totals.duplicates + " possibili duplicati.");
        } finally {
            importing = false;
            importButton.disabled = false;
        }
    }
    importButton.onclick = async () => {
        if (importing) return;
        try {
            const folder = await api.pick_folder();
            if (folder) await importFolders([folder]);
        } catch(e) { el("count").textContent = e.message; }
    };
    window.audioNativeDrop = paths => {
        if (importing) { alert("Importazione già in corso."); return; }
        if (Array.isArray(paths)) importFolders([...new Set(paths)]).catch(e => {
            el("count").textContent = e.message;
        });
    };
    function editTrackMetadata(ids, track){
        const dialog=document.createElement("dialog");
        dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:24px;width:min(560px,88vw);max-height:85vh;overflow:auto";
        const heading=document.createElement("h3");heading.textContent="Modifica metadati · "+ids.length+" brani";
        const explanation=document.createElement("p");explanation.textContent="Seleziona solo i campi da modificare. I file audio originali non cambiano.";
        dialog.append(heading,explanation);
        const fields=[];
        for(const [key,name] of [["title","Titolo"],["artist","Artista"],["album","Release"],["label","Etichetta"],["genre","Genere"],["year","Anno"]]){
            const row=document.createElement("div");row.className="detailrow";
            const label=document.createElement("label"),check=document.createElement("input");check.type="checkbox";label.append(check,document.createTextNode(" "+name));
            const input=document.createElement("input");input.type="text";input.disabled=true;input.maxLength=key==="year"?4:4096;input.value=ids.length===1?(track[key]??""):"";input.setAttribute("aria-label",name);check.onchange=()=>{input.disabled=!check.checked;if(check.checked)input.focus();};
            fields.push({key,check,input});row.append(label,input);dialog.append(row);
        }
        const label=document.createElement("label"),missing=document.createElement("input");missing.type="checkbox";missing.checked=ids.length>1;label.append(missing,document.createTextNode(" Compila solo campi mancanti"));
        const status=document.createElement("p");status.setAttribute("role","status");
        const controls=document.createElement("div");controls.className="actions";
        const save=document.createElement("button"),close=document.createElement("button");save.textContent="Salva";close.textContent="Chiudi";close.onclick=()=>dialog.close();controls.append(save,close);
        let busy=false;
        save.onclick=async()=>{
            const changes={};
            for(const {key,check,input} of fields){if(!check.checked)continue;const value=input.value.trim();if(!value||(key==="year"&&!/^\d{4}$/.test(value))){status.textContent="Inserisci un valore valido per ogni campo selezionato.";return;}changes[key]=key==="year"?Number(value):value;}
            if(!Object.keys(changes).length){status.textContent="Seleziona almeno un campo.";return;}
            if(!missing.checked&&ids.length>1&&!confirm("Sostituire i campi selezionati su "+ids.length+" brani?"))return;
            busy=true;save.disabled=close.disabled=true;status.textContent="Salvataggio…";
            try{const result=await api.library_manage("edit",[ids,changes,missing.checked]);dialog.close();await refreshFilterOptions();await refresh(track.id);el("count").textContent+=" · Metadati aggiornati: "+result.updated+" brani, "+result.fields+" campi";}
            catch(e){status.textContent=e.message;}finally{busy=false;save.disabled=close.disabled=false;}
        };
        dialog.append(label,status,controls);dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault();});dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();
    }
    function libraryMaintenance(){
        const dialog=document.createElement("dialog");dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:24px;width:min(780px,90vw);max-height:85vh;overflow:auto";
        const title=document.createElement("h3");title.textContent="Gestione libreria";
        const controls=document.createElement("div");controls.className="actions";controls.style.flexWrap="wrap";
        const status=document.createElement("p");status.setAttribute("role","status");status.style.whiteSpace="pre-line";
        const list=document.createElement("div");const nav=document.createElement("div");nav.className="actions";
        let mode="duplicates",offset=0,total=0,busy=false;
        const button=(container,label,fn)=>{const b=document.createElement("button");b.textContent=label;b.onclick=()=>run(fn);container.append(b);return b;};
        async function run(fn){if(busy)return;busy=true;dialog.querySelectorAll("button").forEach(b=>b.disabled=true);status.textContent="Operazione in corso…";
            try{await fn();}catch(e){status.textContent=e.message;}finally{busy=false;dialog.querySelectorAll("button").forEach(b=>b.disabled=false);prev.disabled=offset===0;next.disabled=offset+100>=total;}}
        async function render(){
            const result=await api.library_manage("review",[mode,offset,100]);total=result.total;list.replaceChildren();
            status.textContent=mode==="duplicates"?total+" posizioni con file identici (SHA-256). Nessun file verrà eliminato.":total+" posizioni non disponibili. Ricollega solo file identici all’originale.";
            let digest=null;
            for(const item of result.items){
                if(mode==="duplicates"&&item.digest!==digest){digest=item.digest;const h=document.createElement("h4");h.textContent="File identici · "+digest.slice(0,12);list.append(h);}
                const row=document.createElement("p");row.style.overflowWrap="anywhere";const name=document.createElement("strong");name.textContent=[item.artist,item.title].filter(Boolean).join(" — ");row.append(name,document.createElement("br"),document.createTextNode(item.path+(item.available?"":" (non disponibile)")));
                if(!item.available){const b=document.createElement("button");b.textContent="Ricollega file…";b.onclick=()=>run(async()=>{const path=await api.library_manage_pick("audio");if(!path){status.textContent="Operazione annullata.";return;}if(!confirm("Ricollegare il percorso selezionato? Il file verrà controllato tramite SHA-256.")){status.textContent="Operazione annullata.";return;}try{await api.library_manage("relink",[item.id,path]);}catch(e){if(!e.message.includes("Destinazione già catalogata"))throw e;if(!confirm("Il file è già catalogato. Unire il duplicato nel brano originale? Solo se non ci sono dati personali o conflitti. Nessun file audio verrà cancellato.")){status.textContent="Operazione annullata.";return;}await api.library_manage("relink",[item.id,path,true]);}offset=0;await render();await refresh();});row.append(document.createElement("br"),b);}
                list.append(row);
            }
        }
        button(controls,"Duplicati",async()=>{mode="duplicates";offset=0;await render();});
        button(controls,"File non disponibili",async()=>{mode="missing";offset=0;await render();});
        button(controls,"Verifica percorsi",async()=>{const report=await api.library_manage("check",[]);mode="missing";offset=0;await render();status.textContent+="\nControllati: "+report.checked+" · Nuovi non disponibili: "+report.missing+" · Errori: "+report.errors;await refresh();});
        button(controls,"Crea backup…",async()=>{const path=await api.library_manage_pick("backup");if(!path){status.textContent="Operazione annullata.";return;}const r=await api.library_manage("backup",[path]);status.textContent="Backup verificato: "+r.path+"\nBrani: "+r.tracks+" · Copertine: "+r.covers+" · Copertine già mancanti: "+r.missing_covers+". I file audio non sono inclusi.";});
        button(controls,"Ripristina backup…",async()=>{const archive=await api.library_manage_pick("restore");if(!archive){status.textContent="Operazione annullata.";return;}const folder=await api.pick_folder();if(!folder){status.textContent="Operazione annullata.";return;}const r=await api.library_manage("restore",[archive,folder]);status.textContent="Ripristino verificato in una cartella separata:\n"+r.path+"\nBrani: "+r.tracks+" · Copertine: "+r.covers+"\nIl catalogo attivo NON è stato sostituito. Per utilizzarlo, chiudi tutte le finestre di Music Library. Rinomina la cartella attiva senza cancellarla, poi copia la cartella music_library ripristinata al suo posto. Non unire le due cartelle.\nCartella attiva: "+r.active_path;});
        const prev=button(nav,"‹ Precedenti",async()=>{offset=Math.max(0,offset-100);await render();});const next=button(nav,"Successivi ›",async()=>{offset+=100;await render();});
        const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>dialog.close();
        dialog.append(title,controls,status,list,nav,close);dialog.addEventListener("cancel",e=>{if(busy)e.preventDefault();});dialog.addEventListener("close",()=>dialog.remove(),{once:true});document.body.append(dialog);dialog.showModal();run(render);
    }
    const monitorButton=document.createElement("button");
    monitorButton.textContent="Cartelle monitorate";
    el("nav").append(monitorButton);
    monitorButton.onclick=async()=>{
        try{
            const dialog=document.createElement("dialog");
            dialog.style.cssText="background:#20383e;color:#edf4f5;border:1px solid #d4aa70;padding:20px;max-width:75vw;max-height:80vh;overflow:auto";
            dialog.dataset.libraryDialog="storage";
            const heading=document.createElement("h3");heading.textContent="Cartelle monitorate";
            const explanation=document.createElement("p");explanation.textContent="Aggiornamento automatico ogni 60 secondi. Rimuovere una cartella dal monitoraggio non elimina i brani.";
            const list=document.createElement("div");
            const render=async()=>{
                const result=await api.library_monitor_status();
                list.replaceChildren();
                if(!result.folders.length)list.textContent="Nessuna cartella monitorata.";
                for(const folder of result.folders){
                    const row=document.createElement("p");row.textContent=folder.path+" — "+folder.status+" ";
                    const remove=document.createElement("button");remove.textContent="Interrompi monitoraggio";
                    remove.onclick=async()=>{remove.disabled=true;try{await api.library_monitor_remove(folder.path);await render();}catch(e){remove.disabled=false;el("count").textContent=e.message;}};
                    row.append(remove);list.append(row);
                }
            };
            await render();
            const close=document.createElement("button");close.textContent="Chiudi";close.onclick=()=>dialog.close();
            const maintenance=document.createElement("button");maintenance.textContent="Gestione libreria…";maintenance.onclick=()=>{dialog.close();libraryMaintenance();};
            dialog.append(heading,explanation,list,maintenance,close);
            dialog.addEventListener("close",()=>dialog.remove(),{once:true});
            document.body.append(dialog);dialog.showModal();
        }catch(e){el("count").textContent=e.message;}
    };
    let monitorRevision=0, pollingMonitor=false;
    async function pollMonitor(){
        if(pollingMonitor || importing || document.querySelector("dialog[open]") || selection.size>1)return;
        pollingMonitor=true;
        try{
            const status=await api.library_monitor_status();
            if(status.revision!==monitorRevision && !importing && !document.querySelector("dialog[open]") && selection.size<=1){
                await refreshFilterOptions();
                await refresh(selected);
                monitorRevision=status.revision;
            }
        }catch(e){console.error("Monitoraggio libreria:",e);}
        finally{pollingMonitor=false;}
    }
    pollMonitor();
    setInterval(pollMonitor,5000);
    pollEnrichment();
    setInterval(pollEnrichment,5000);
    refresh();
}
prepareMusicLibrary();
if (window.pywebview?.api) startMusicLibrary();
else window.addEventListener("pywebviewready", startMusicLibrary, {once:true});


