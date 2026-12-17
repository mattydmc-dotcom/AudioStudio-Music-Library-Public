"""Conservative label proposals from indexed music-store results (no page downloads)."""
import re
from urllib.parse import urlsplit
from .metadata_matching import normalize,split_title

DOMAINS=("beatport.com","traxsource.com","bandcamp.com","junodownload.com","beatstats.com")
# BeatStats publishes rankings of Beatport's underlying track and label data.
# https://www.beatstats.com/contact/home/list
PROVENANCE = {"beatstats.com": "beatport.com"}
JOIN_WORDS={"and","feat","ft","featuring","vs","with"}
# Explicit separators or recognised next metadata field; never infer a label from a genre.
END_FIELD=re.compile(r"\s*(?:[|·•;]|\.{2,}|…|\.\s+)|\s+(?=(?:Release Date|Released|Data di uscita|Data di pubblicazione|Genere|Catalog(?:ue)?|Genre|BPM|Key|Duration|Time|Preview|Buy|Chart Stats|Track profile|Read more|Add to)\b)",re.I)
# The glued form "LabelJOOF AURA" occurs in indexed track profiles; use a separate case-safe check.
GLUED=re.compile(r"\bLabel(?=[A-Z])")
RELEASE_FIELD = re.compile(r"(?:^|[|·•;]\s*)(?:album|release)\s*[:：]\s*", re.I)
RELEASE_END = re.compile(r"\s*[|·•;…]|\.{2,}|\s+(?=(?:label|etichetta|catalog(?:ue)?|genre|released|release date)\s*[:：])",re.I)

def matching_release(description, album_name, base):
    if not album_name or album_name == base or album_name in {"unknown", "unknown album", "album sconosciuto"}:
        return False
    named = {normalize(RELEASE_END.split(description[m.end():], maxsplit=1)[0])
             for m in RELEASE_FIELD.finditer(description)}
    return named == {album_name}

def domain_for(url):
    try:
        p=urlsplit(url)
        host=p.hostname or ""
    except ValueError:
        return None
    if p.scheme!="https":
        return None
    domain=next((d for d in DOMAINS if host==d or host.endswith("."+d)),None)
    if not domain:
        return None
    path=p.path.lower()
    if domain in ("beatport.com","beatstats.com","bandcamp.com") and not any(x in path for x in ("/track/","/release/","/album/")):
        return None
    if domain=="traxsource.com" and not any(x in path for x in ("/track/","/title/","/release/")):
        return None
    if domain=="junodownload.com" and "/products/" not in path:
        return None
    return domain

def phrase(needle,haystack):
    return bool(needle and (" "+needle+" ") in (" "+haystack+" "))

def clean_label(value):
    value=" ".join(str(value or "").strip(" \t:.-|·•[]\"“”").split())
    key=normalize(value)
    if not 2<=len(value)<=90 or not key or len(key.split())>9 or not any(c.isalpha() for c in value):
        return None
    if any(c in value for c in "<>{}[]?=$€") or "http" in value.casefold():
        return None
    if key in {"label","record label","unknown","not available","n a","unknown label","genre","none","various artists","trance","house","techno","progressive house","progressive trance","dance","electronic"}:
        return None
    if re.search(r"\b(?:remix|mix|extended|original|radio edit|duration|bpm|preview|download now|released on|release date|add to|music store)\b",key):
        return None
    if re.search(r"\b(?:is a|was released|find out|read more|offers|and more|has released|look for|click here|not found|from the|by the|the label)\b",key):
        return None
    if key.split()[0] in {"and","or","with","for","of","by","from","genre","artist","title","release","label"}:
        return None
    return value

def explicit_labels(item,domain):
    hits=[]
    title=str(item.get("title") or "")
    text=str(item.get("description") or "")
    # Beatport publishes the label in the final bracket in its indexed release title.
    if domain=="beatport.com":
        m=re.search(r"\[([^\[\]]{2,90})\]\s*(?:\|.*)?$",title)
        if m:
            label=clean_label(m.group(1))
            if label:hits.append(label)
    sources=[text]
    supplemental=item.get("label_text")
    if isinstance(supplemental,list):
        sources.extend(x for x in supplemental if isinstance(x,str))
    for src in sources:
        # General label marker requires punctuation/space; only exact "Label[A-Z]" allows concatenation.
        markers=list(re.finditer(r"\b(?:record\s+label|label|etichetta(?:\s+discografica)?)(?:\s*[:：.·•|]\s*|\s+)",src,re.I))
        markers+=list(GLUED.finditer(src))
        for m in markers:
            tail=src[m.end():].strip()
            parts=END_FIELD.split(tail,maxsplit=1)
            label=clean_label(parts[0])
            if label:hits.append(label)
    unique={}
    for label in hits:
        unique.setdefault(normalize(label),label)
    return list(unique.values())

def suggest_labels(results,artist,title,album=""):
    """Return enriched results and label candidates; auto eligibility requires two catalog origins that name the local release."""
    base,version=split_title(title)
    artist_words=set(normalize(artist).split())-JOIN_WORDS
    album_name=normalize(album)
    grouped={}
    ambiguous=False
    output=[]
    for item in results:
        result=dict(item)
        domain=domain_for(result.get("url",""))
        heading=normalize(result.get("title"))
        description=str(result.get("description") or "")
        details=normalize(description)
        combined=heading+" "+details
        title_ok=phrase(base,heading)
        artist_ok=bool(artist_words and artist_words<=set(combined.split()))
        album_ok=not album_name or album_name==base or phrase(album_name,combined)
        version_ok=not version or phrase(version,combined)
        if domain and title_ok and artist_ok and album_ok:
            labels=explicit_labels(result,domain)
            if len(labels)>1:
                ambiguous=True
            if len(labels)==1:
                label=labels[0]
                # If a local version is specified, absent/other versions are only manual leads.
                strong=bool(version_ok and artist_words<=set(heading.split()) and (not version or phrase(version,heading)))
                if not version and re.search(r"\b(?:remix|extended|radio edit|dub|instrumental|remaster(?:ed)?|club mix|edit)\b",heading):
                    strong=False
                if version and not version_ok:
                    # An indexed release page can omit the mix; a track page for another mix is unsafe.
                    if "/release/" not in result["url"] and "/album/" not in result["url"]:
                        output.append(result)
                        continue
                result["suggested_label"]=label
                result["label_match"]="exact" if strong else "review"
                key=normalize(label)
                origin=PROVENANCE.get(domain,domain)
                release_match=bool(strong and domain==origin and matching_release(description,album_name,base))
                group=grouped.setdefault(key,{"label":label,"sources":[],"domains":set(),
                                              "exact_origins":set(),"release_origins":set()})
                group["domains"].add(domain)
                if strong:group["exact_origins"].add(origin)
                if release_match:group["release_origins"].add(origin)
                group["sources"].append({"url":result["url"],"domain":domain,"exact":strong,
                                         "release_match":release_match})
        output.append(result)
    proposals=[]
    for group in grouped.values():
        sources=sorted(group["sources"],key=lambda x:(not x["release_match"],not x["exact"]))
        proposals.append({"label":group["label"],"sources":sources,"domain_count":len(group["domains"]),
                          "exact_count":len(group["exact_origins"]),"release_count":len(group["release_origins"]),
                          "auto_eligible":False})
    proposals.sort(key=lambda x:(-x["exact_count"],-x["domain_count"]))
    if not ambiguous and len(proposals)==1 and proposals[0]["release_count"]>=2:
        proposals[0]["auto_eligible"]=True
    return output,proposals
