"""Experimental, offline visual metadata probe; not a production web provider.

Accepts a screenshot and explicit rectangles for one release. No network,
HTML extraction, catalogue writes, automatic matching or download.
"""
import argparse
import json
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageOps

from .metadata_matching import normalize

def _visible_date(value):
    """Only a standalone, complete calendar date; never infer missing digits."""
    value=re.sub(r"\s*[-–—]\s*","-",value)
    value=re.sub(r"\s*\.\s*",".",value)
    for pattern,fmt in ((r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}","%Y-%m-%d"),
                        (r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}","%d.%m.%Y")):
        if re.fullmatch(pattern,value):
            try:
                return datetime.strptime(value,fmt)
            except ValueError:
                return None
    return None


def parse_text(source, text, artist, release, allow_partial_artists=False):
    """Return a review-only proposal, rejecting uncertain release identity."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if source == "elektrobeats":
        keys = {"Artist":"artist", "Title":"album", "Label":"label",
                "Released":"date", "Genre":"genre", "Catalog":"catalog"}
        result = {}
        for line in lines:
            key, _, value = line.partition(":")
            if key not in keys or not value.strip():
                continue
            field = keys[key]
            if field in result:
                raise ValueError("Più schede o campi ripetuti: isolare una release.")
            result[field] = value.strip()
    elif source == "beatport":
        if len(lines) < 2:
            raise ValueError("Intestazione release non leggibile.")
        result = {"album":lines[0], "artist":lines[1]}
        keys = {"Data di uscita":"date", "Released":"date", "Release Date":"date",
                "Etichetta":"label", "Label":"label", "Catalogo":"catalog", "Catalog":"catalog"}
        patterns=[(re.compile(r"^"+r"\s+".join(map(re.escape,key.split()))+
                     r"(?:\s*:\s*|\s+|$)(.*)$",re.I),field)
                  for key,field in keys.items()]
        def field_line(line):
            for pattern,field in patterns:
                match=pattern.fullmatch(line)
                if match:
                    return field,match[1].strip()
            return None
        index=2
        seen=set()
        unused=set()
        while index<len(lines):
            match=field_line(lines[index])
            index+=1
            if not match:
                unused.add(index-1)
                continue
            field,value=match
            if field in seen:
                raise ValueError("Campo ripetuto: isolare una release.")
            seen.add(field)
            # WinRT may emit the complete date BEFORE its visible key.
            # Only use an adjacent, unused standalone calendar date and
            # refuse competing values rather than choosing an arbitrary one.
            if field=="date" and not value:
                prior=index-2
                before=_visible_date(lines[prior]) if prior in unused else None
                after=_visible_date(lines[index]) if index<len(lines) else None
                if before and after and before!=after:
                    raise ValueError("Date della release discordanti")
                if before:
                    value=lines[prior]
                    unused.remove(prior)
                    if after:
                        index+=1
                elif after:
                    value=lines[index]
                    index+=1
            # WinRT OCR can also put other keys above their values.
            elif not value and index<len(lines) and not field_line(lines[index]):
                value=lines[index]
                index+=1
            if value:
                result[field]=value
    else:
        raise ValueError("Fonte non supportata")
    def artist_key(value):
        return normalize(re.sub(r"\s*(?:&|,|\band\b)\s*", " ", value or "", flags=re.I))
    mismatch="La release non corrisponde esattamente all'identità richiesta."
    if (not artist_key(artist) or not normalize(release) or
            normalize(result.get("album")) != normalize(release)):
        raise ValueError(mismatch)
    if artist_key(result.get("artist")) != artist_key(artist):
        # Only a review candidate for an omitted collaborator, never a fuzzy
        # artist match. The caller must also verify the known release and year.
        def artist_list(value):
            return [normalize(part) for part in re.split(r"\s*(?:&|,|\band\b)\s*",value or "",flags=re.I) if normalize(part)]
        wanted=artist_list(artist)
        seen=artist_list(result.get("artist"))
        if not (source=="beatport" and allow_partial_artists and len(seen)>=1
                and len(wanted)==len(seen)+1 and len(set(wanted))==len(wanted)
                and len(set(seen))==len(seen) and set(seen)<set(wanted)
                and [part for part in wanted if part in seen]==seen):
            raise ValueError(mismatch)
        result["_artist_unverified"]=True
    date = result.get("date","")
    if source=="beatport":
        # Only normalize whitespace surrounding visible date separators.
        # Never change label characters or guess missing digits.
        date=re.sub(r"\s*[-–—]\s*","-",date)
        date=re.sub(r"\s*\.\s*",".",date)
        if date:result["date"]=date
    for fmt in ("%Y-%m-%d","%d.%m.%Y"):
        try:
            result["year"] = datetime.strptime(date,fmt).year
            break
        except ValueError:
            pass
    if "year" not in result:
        result.pop("date",None)
    return result


def crop(image, box, square=False):
    if len(box)!=4 or not all(type(v) is int for v in box):
        raise ValueError("Coordinate non valide")
    x1,y1,x2,y2 = box
    if not (0<=x1<x2<=image.width and 0<=y1<y2<=image.height):
        raise ValueError("Rettangolo fuori dallo screenshot")
    if square and (x2-x1<100 or abs((x2-x1)-(y2-y1))>2):
        raise ValueError("Copertina non quadrata o troppo piccola")
    if square:
        side=min(x2-x1,y2-y1)
        return image.crop((x1,y1,x1+side,y1+side))
    return image.crop(box)


def probe(source, screenshot, text_box, cover_box, artist, release, tesseract="tesseract"):
    with Image.open(screenshot) as image:
        if image.width*image.height>40_000_000:
            raise ValueError("Screenshot troppo grande")
        region = ImageOps.grayscale(crop(image,text_box))
        if source=="beatport":
            region=ImageOps.invert(region)
        region=region.resize((region.width*2,region.height*2))
        artwork=crop(image,cover_box,square=True).convert("RGB")
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/"release.png"
        region.save(path)
        result=subprocess.run([tesseract,str(path),"stdout","--psm","6"],
                              check=True,capture_output=True,encoding="utf-8",timeout=30)
        proposal=parse_text(source,result.stdout,artist,release)
    return proposal,artwork


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",choices=["beatport","elektrobeats"])
    parser.add_argument("screenshot",type=Path)
    parser.add_argument("--text-box",required=True,nargs=4,type=int)
    parser.add_argument("--cover-box",required=True,nargs=4,type=int)
    parser.add_argument("--artist",required=True)
    parser.add_argument("--release",required=True)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--tesseract",default="tesseract")
    args=parser.parse_args()
    proposal,artwork=probe(args.source,args.screenshot,args.text_box,args.cover_box,
                           args.artist,args.release,args.tesseract)
    artwork.save(args.output,"PNG")
    print(json.dumps({"review_required":True,"release_only":True,"metadata":proposal,
                      "cover_size":artwork.size},ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
