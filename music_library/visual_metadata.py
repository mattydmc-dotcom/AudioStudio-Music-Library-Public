"""Visual catalogue lookup: coordinates and pixels only; no webpage text extraction."""
import base64
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from PIL import Image, ImageOps
from .metadata_overrides import WEB_FIELDS, effective, is_missing, web_missing, apply
from .metadata_matching import normalize, split_title
from .visual_probe import crop, parse_text

MAX_BATCH = 5
MAX_CARDS = 5
HOST = "elektrobeats.org"


def search_url(artist, title):
    if not normalize(artist) or not normalize(title):
        raise ValueError("Artista e titolo obbligatori")
    # Search for the precise title, including the mix when known.
    return "https://"+HOST+"/music?"+urlencode({"task":"search","search":(artist+" "+title)[:400]})


def beatport_search_url(artist, title):
    if not normalize(artist) or not normalize(title):
        raise ValueError("Artista e titolo obbligatori")
    return "https://www.beatport.com/search?"+urlencode({"q":(artist+" "+title)[:400]})


def allowed_url(value, source="elektrobeats", image=False):
    try:
        p = urlsplit(value)
        hosts = (HOST,"www."+HOST) if source=="elektrobeats" else (
            ("beatport.com","www.beatport.com","geo-media.beatport.com") if image else ("beatport.com","www.beatport.com"))
        return source in ("elektrobeats","beatport") and p.scheme == "https" and p.hostname in hosts and p.port in (None,443) and not p.username and not p.password
    except ValueError:
        return False


BEATPORT_LOCALE = r"(?:/(?:en|it|es|fr|de|ja|nl|pt))?"


def beatport_release_url(url):
    return allowed_url(url,"beatport") and bool(re.fullmatch(BEATPORT_LOCALE+r"/release/[a-zA-Z0-9_-]+/[0-9]+/?",urlsplit(url).path))


def beatport_search_page(url):
    return allowed_url(url,"beatport") and bool(re.fullmatch(BEATPORT_LOCALE+r"/search/?",urlsplit(url).path))


def screenshot_header_boxes(image_size):
    """User captures from the top-left cover corner to its bottom-right row,
    including the whole text panel to the right, with no margins."""
    width,height=image_size
    if height<120 or width<height+180 or width*height>16_000_000:
        raise ValueError("Ritaglia la sola intestazione: copertina quadrata a sinistra e testo a destra")
    return (height,0,width,height),(0,0,height,height)


def locate_boxes(geometry, image_size):
    """Convert viewport CSS coordinates to actual screenshot pixels (including DPI)."""
    width,height = image_size
    vw,vh = geometry["viewport"]
    if vw<=0 or vh<=0:
        raise ValueError("Viewport non valido")
    sx,sy = width/vw,height/vh
    left,top,right,bottom = geometry["cover"]
    textleft,texttop,textright,textbottom = geometry["text"]
    def box(coords):
        return tuple(round(v*(sx if i%2==0 else sy)) for i,v in enumerate(coords))
    cover=box((left,top,right,bottom))
    text=box((textleft,texttop,textright,textbottom))
    if abs((cover[2]-cover[0])-(cover[3]-cover[1]))>2:
        raise ValueError("Copertina non quadrata")
    if text[0]<cover[2] or text[1]<cover[1] or text[3]>cover[3] or text[2]-text[0]<120:
        raise ValueError("Scheda non isolata")
    return text,cover


def ocr_engine(root):
    root=Path(root)
    for name in ("tesseract.exe","tesseract"):
        path=root/"Engine"/"OCR"/name
        if path.is_file():
            return str(path)
    installed=shutil.which("tesseract")
    if installed:
        return installed
    if sys.platform=="win32":
        shell=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        if shell.is_file():
            return ("windows-ocr",str(shell))
    return None

# Windows.Media.Ocr is part of Windows, not a downloaded model. Respect the
# system's existing language packs and PowerShell policy; no policy bypass.
WIN_OCR = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Media.Ocr,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult,Windows.Media.Ocr,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
  $_.GetParameters().Length -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await($operation,$type) {
  $task=$asTask.MakeGenericMethod($type).Invoke($null,@($operation))
  $task.GetAwaiter().GetResult()
}
$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:AUDIOSTUDIO_OCR_IMAGE)) ([Windows.Storage.StorageFile])
$stream=Await ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
$decoder=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap=Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'OCR language not available' }
$result=Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach($line in $result.Lines){[Console]::WriteLine($line.Text)}
$stream.Dispose()
$bitmap.Dispose()
"""

def recognize(file,engine):
    if isinstance(engine,tuple) and engine[0]=="windows-ocr":
        env={**os.environ,"AUDIOSTUDIO_OCR_IMAGE":str(file.resolve())}
        command=[engine[1],"-NoLogo","-NoProfile","-NonInteractive","-Command",WIN_OCR]
    else:
        env=None
        command=[engine,str(file),"stdout","--psm","6"]
    try:
        return subprocess.run(command,env=env,capture_output=True,encoding="utf-8",
                              check=True,timeout=12,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
    except (OSError,subprocess.SubprocessError,UnicodeError) as exc:
        raise RuntimeError("OCR locale non disponibile o non riuscito") from exc


def read_pixels(image, text_box, cover_box, local, engine, source="elektrobeats", diagnostics=None, allow_partial_artists=False):
    """Read an isolated single-release card, reject ambiguous editions."""
    text_img=ImageOps.grayscale(crop(image,text_box))
    if text_img.resize((1,1)).getpixel((0,0))<100: # dark background
        text_img=ImageOps.invert(text_img)
    if source=="beatport":
        text_img=ImageOps.autocontrast(text_img)
        text_img=ImageOps.expand(text_img,border=12,fill=255)
    text_img=text_img.resize((text_img.width*2,text_img.height*2))
    with tempfile.TemporaryDirectory() as temp:
        file=Path(temp)/"card.png"
        text_img.save(file)
        text=recognize(file,engine)
    if diagnostics is not None:
        diagnostics.append(text[:600])
    # A release title alone cannot prove a particular album track or remix. Only
    # propose single releases whose displayed title agrees with the actual track.
    if source=="elektrobeats" and not any(line.strip()=="Type: Single" for line in text.splitlines()):
        raise ValueError("La scheda non identifica un singolo")
    try:
        data=parse_text(source,text,local["artist"],local["title"],allow_partial_artists)
    except ValueError:
        # Original/extended versions are often omitted on the single's cover.
        # This is only a candidate, never automatic confirmation of the mix.
        base,version=split_title(local["title"])
        titles=([line.partition(":")[2].strip() for line in text.splitlines() if line.startswith("Title:")]
                if source=="elektrobeats" else [line.strip() for line in text.splitlines() if line.strip()][:1])
        if version not in ("original mix","extended mix","extended","original") or len(titles)!=1 or normalize(titles[0])!=base:
            raise
        data=parse_text(source,text,local["artist"],titles[0],allow_partial_artists)
        data["_mix_unverified"]=True
    if data.get("_artist_unverified"):
        # An omitted collaborator never establishes exact identity. Require
        # both independently known album and year, plus readable label.
        if (is_missing(local.get("album")) or normalize(local["album"])!=normalize(data["album"])
                or is_missing(local.get("year")) or not data.get("year")
                or normalize(local["year"])!=normalize(data["year"]) or not data.get("label")):
            raise ValueError("La release non corrisponde esattamente all'identità richiesta.")
    if source=="beatport":
        # The release header does not prove which mix is present. Only
        # propose reliable fields. If the year already exists, an unreadable
        # date must not prevent a verified identity and readable new label.
        if not data.get("label") and not data.get("year"):
            raise ValueError("Etichetta e data non leggibili")
        if not data.get("label") and is_missing(local.get("label")):
            raise ValueError("Etichetta non leggibile")
        if not data.get("year") and is_missing(local.get("year")):
            raise ValueError("Data non leggibile")
        data["_mix_unverified"]=True
    if local.get("album") and normalize(local["album"])!=normalize(data["album"]):
        raise ValueError("Release diversa da quella già presente")
    for name in ("label","year"):
        if not is_missing(local.get(name)) and data.get(name) and (
            normalize(local[name])!=normalize(data[name])):
            raise ValueError("Dati della release discordanti")
    cover=crop(image,cover_box,square=True).convert("RGB")
    if all(lo==hi for lo,hi in cover.getextrema()):
        cover=None
    return data,cover


def read_automatic_beatport_pixels(image, text_box, cover_box, local, engine, diagnostics=None):
    """Retry a missing field once with a compact upper text panel.

    Leave the manual screenshot reader unchanged. An omitted collaborator
    may be proposed only for explicit review with corroborating album/year.
    """
    candidate=None
    try:
        candidate=read_pixels(image,text_box,cover_box,local,engine,"beatport",diagnostics,allow_partial_artists=True)
        if not candidate[0].get("_artist_unverified"):
            return candidate
    except ValueError as exc:
        if str(exc) not in ("Data non leggibile","Etichetta non leggibile","Etichetta e data non leggibili",
                           "La release non corrisponde esattamente all'identità richiesta."):
            raise
    left,top,right,bottom=text_box
    compact=(left,top,right,top+round((bottom-top)*0.60))
    if diagnostics is not None:
        diagnostics.append("Secondo tentativo: pannello superiore compatto")
    try:
        second=read_pixels(image,compact,cover_box,local,engine,"beatport",diagnostics,
                           allow_partial_artists=candidate is None)
    except ValueError as exc:
        if candidate is not None and str(exc) in (
                "La release non corrisponde esattamente all'identità richiesta.",
                "Data non leggibile","Etichetta non leggibile","Etichetta e data non leggibili"):
            return candidate
        raise
    if candidate is not None:
        # Never silently choose between different label/date readings.
        for key in ("label","year"):
            if candidate[0].get(key) and second[0].get(key) and candidate[0][key]!=second[0][key]:
                raise ValueError("Le due letture OCR non coincidono")
    return second


def _review_labels(transcripts):
    """Read only explicitly named label fields; never infer or fix their text."""
    values=set()
    for transcript in transcripts:
        # Diagnostics are bounded; do not use a potentially truncated last line.
        if len(transcript)>=600 and not transcript.endswith("\n"):
            transcript=transcript.rpartition("\n")[0]
        lines=[line.strip() for line in transcript.splitlines() if line.strip()]
        for index,line in enumerate(lines):
            match=re.fullmatch(r"(?:Etichetta|Label)(?:\s*:\s*|\s+|$)(.*)",line,re.I)
            if not match:
                continue
            value=match[1].strip()
            if not value and index+1<len(lines):
                following=lines[index+1]
                if not re.match(r"^(?:Etichetta|Label|Catalogo|Catalog|Release Date|Data di uscita|Released)(?:\s|:|$)",following,re.I):
                    value=following
            if value and len(value)<=200 and any(c.isalpha() for c in value):
                values.add(value)
    return values


def read_beatport_review_pixels(image,text_box,cover_box,local,engine,diagnostics=None):
    """Fallback to a human-reviewed label/cover, not an accepted identity."""
    readings=diagnostics if diagnostics is not None else []
    try:
        return read_automatic_beatport_pixels(image,text_box,cover_box,local,engine,readings)
    except ValueError as exc:
        # Only OCR/identity failures qualify; geometry and capture errors do not.
        if str(exc) not in (
            "La release non corrisponde esattamente all'identità richiesta.",
            "Intestazione release non leggibile.","Release diversa da quella già presente",
            "Dati della release discordanti","Le due letture OCR non coincidono",
            "Etichetta e data non leggibili","Etichetta non leggibile","Data non leggibile",
            "Campo ripetuto: isolare una release.","Date della release discordanti"):
            raise
        reason=str(exc)
    labels=_review_labels(readings)
    artwork=crop(image,cover_box,square=True).convert("RGB")
    if all(lo==hi for lo,hi in artwork.getextrema()):
        artwork=None
    data={"_visual_unverified":True,"_review_reason":reason,"_mix_unverified":True}
    # A conflict is shown in the review, not resolved by guessing.
    if len(labels)==1:
        data["label"]=next(iter(labels))
    elif len(labels)>1:
        data["_review_reason"]+=" Etichette OCR discordanti: "+" / ".join(sorted(labels))
    else:
        data["_review_reason"]+=" Etichetta non leggibile."
    return data,artwork


def prepare_proposal(catalog,track_id,data,cover,url,local):
    if not ((allowed_url(url) and urlsplit(url).path=="/music") or beatport_release_url(url)):
        raise ValueError("Fonte visuale non valida")
    current=effective(catalog,track_id)
    identity={f:local.get(f) for f in ("artist","title","album","duration","year","label")}
    if any(current.get(f)!=v for f,v in identity.items()):
        raise ValueError("Il brano è cambiato durante la ricerca")
    missing=web_missing(catalog,track_id)
    changes=[{"field":f,"current":current.get(f),"proposed":data[f]} for f in WEB_FIELDS
             if f in missing["missing"] and f in data and not is_missing(data[f])]
    artwork=None
    if missing["missing_cover"] and cover is not None:
        buffer=io.BytesIO()
        cover.thumbnail((512,512))
        cover.save(buffer,"JPEG",quality=90)
        artwork=buffer.getvalue()
    return {"provider":"web","external_id":"visual","source_url":url,"track_id":track_id,
            "identity":identity,"changes":changes,"artwork":artwork,"mix_unverified":bool(data.get("_mix_unverified")),
            "artist_unverified":bool(data.get("_artist_unverified")),
            "artist_read":data.get("artist") if data.get("_artist_unverified") else None,
            "visual_unverified":bool(data.get("_visual_unverified")),
            "review_reason":data.get("_review_reason"),"header_preview":data.get("_header_preview")}


def public_proposal(proposal):
    return {"track_id":proposal["track_id"],"url":proposal["source_url"],
            "mix_unverified":proposal["mix_unverified"],"artist_unverified":proposal.get("artist_unverified",False),
            "artist_read":proposal.get("artist_read"),"artist_expected":proposal["identity"].get("artist"),
            "visual_unverified":proposal.get("visual_unverified",False),
            "review_reason":proposal.get("review_reason"),"header_preview":proposal.get("header_preview"),
            "changes":[{"field":x["field"],"value":x["proposed"]} for x in proposal["changes"]],
            "cover":("data:image/jpeg;base64,"+base64.b64encode(proposal["artwork"]).decode("ascii")) if proposal["artwork"] else None}


def confirm_proposal(catalog,proposal,fields,save_cover,cache_dir):
    """Preserve existing data. The proposal is held server-side, never built from UI input."""
    if not isinstance(fields,list) or not all(isinstance(f,str) for f in fields) or type(save_cover) is not bool:
        raise ValueError("Conferma non valida")
    if not set(fields)<={v["field"] for v in proposal["changes"]} or save_cover and not proposal["artwork"]:
        raise ValueError("Campo non disponibile")
    track_id=proposal["track_id"]
    local=effective(catalog,track_id)
    if any(local.get(f)!=v for f,v in proposal["identity"].items()):
        raise ValueError("I dati sono cambiati: ripetere l'analisi")
    result={"updated":0,"cover":False}
    if fields:
        result.update(apply(catalog,proposal,fields))
    if save_cover:
        from .covers import cache_image
        target=cache_image(proposal["artwork"],cache_dir)
        if not target:
            raise ValueError("Immagine non valida")
        # Never replace a cover filled by the background worker while reviewing.
        with catalog.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            from .query import BASE
            expected={**proposal["identity"],**{v["field"]:v["proposed"] for v in proposal["changes"] if v["field"] in fields and v["field"] in proposal["identity"]}}
            row=c.execute("SELECT t.artist,t.title,t.album,t.duration,t.year,t.label"+BASE+" WHERE t.id=?",(track_id,)).fetchone()
            if row and all(row[f]==v for f,v in expected.items()):
                written=c.execute("""INSERT INTO imported_details(track_id,cover) VALUES(?,?)
                    ON CONFLICT(track_id) DO UPDATE SET cover=excluded.cover
                    WHERE imported_details.cover IS NULL OR imported_details.cover=''""",(track_id,target.name))
                result["cover"]=bool(written.rowcount)
                if result["cover"]:
                    c.execute("""CREATE TABLE IF NOT EXISTS cover_art_sources(
                        track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                        provider TEXT NOT NULL, external_id TEXT NOT NULL, source_url TEXT NOT NULL, cover TEXT NOT NULL)""")
                    c.execute("""INSERT INTO cover_art_sources(track_id,provider,external_id,source_url,cover) VALUES(?,?,?,?,?)
                        ON CONFLICT(track_id) DO UPDATE SET provider=excluded.provider,external_id=excluded.external_id,source_url=excluded.source_url,cover=excluded.cover""",
                        (track_id,"visual","screenshot",proposal["source_url"],target.name))
    return result
