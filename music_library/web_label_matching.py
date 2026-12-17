"""Conservative label proposals from indexed music-store results (no page downloads)."""
import re
from urllib.parse import urlsplit
from .metadata_matching import normalize,split_title

PRIMARY_DOMAINS=("beatport.com","traxsource.com","bandcamp.com","junodownload.com","discogs.com","musicbrainz.org")
SECONDARY_DOMAINS=("beatstats.com","trancehq.live","playednext.com","1001tracklists.com","songstats.com")
VIDEO_DOMAINS=("youtube.com","youtu.be")

def manual_only(url):
    """Beatport links are consultable, not inputs to automatic enrichment."""
    try:
        host=urlsplit(url or "").hostname or ""
    except (ValueError,TypeError):
        return False
    return host=="beatport.com" or host.endswith(".beatport.com")
DOMAINS=PRIMARY_DOMAINS+SECONDARY_DOMAINS+VIDEO_DOMAINS
JOIN_WORDS={"and","feat","ft","featuring","vs","with","x"}
VERSION_MARKER=re.compile(r"\b(?:remix|mix|extended|original|radio edit|dub|instrumental|remaster(?:ed)?|edit|version)\b")
RELEASE_PATHS=("/release/","/album/","/title/")
# Explicit separators or recognised next metadata field; never infer a label from a genre.
END_FIELD=re.compile(r"\s*(?:[|·•;]|\.{2,}|…|\.\s+|\*+(?=\s|$))|\s+(?=(?:Release Date|Released|Data di uscita|Data di pubblicazione|Genere|Catalog(?:ue)?|Genre|BPM|Key|Duration|Time|Preview|Buy|Chart Stats|Track profile|Read more|Add to)\b)",re.I)
# The glued form "LabelJOOF AURA" occurs in indexed track profiles; use a separate case-safe check.
GLUED=re.compile(r"\bLabel(?=[A-Z])")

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
    if domain in ("discogs.com","musicbrainz.org","trancehq.live") and "/release/" not in path:
        return None
    if domain=="playednext.com" and not any(p in path for p in ("/morceaux/","/tracks/","/track/")):
        return None
    if domain in ("1001tracklists.com","songstats.com") and "/track/" not in path:
        return None
    if domain=="youtube.com" and path!="/watch":
        return None
    if domain=="youtu.be" and path in ("","/"):
        return None
    # Short YouTube links and full links are the same source, not a second domain.
    return "youtube.com" if domain=="youtu.be" else domain

def phrase(needle,haystack):
    return bool(needle and (" "+needle+" ") in (" "+haystack+" "))

def clean_label(value):
    value=" ".join(str(value or "").strip(" \t:.-|·•[]*\"“”").split())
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
        # Video descriptions must explicitly identify a label, not prose mentioning a label.
        pattern=r"\b(?:record\s+label|label|etichetta(?:\s+discografica)?)"
        if domain in VIDEO_DOMAINS:
            pattern+=r"\s*[:：]\s*"
        else:
            pattern+=r"(?:\s*[:：.·•|]\s*|\s+)"
        markers=list(re.finditer(pattern,src,re.I))
        if domain not in VIDEO_DOMAINS:
            markers+=list(GLUED.finditer(src))
        for m in markers:
            tail=src[m.end():].strip()
            parts=END_FIELD.split(tail,maxsplit=1)
            label=clean_label(parts[0])
            if label:hits.append(label)
    return merge_label_aliases(hits)

def merge_label_aliases(labels):
    """Treat base label and one parent-company qualifier as the same label, never two differing qualifiers."""
    unique={}
    for label in labels:
        unique.setdefault(normalize(label),label)
    qualified={}
    for key,label in unique.items():
        match=re.fullmatch(r"(.+?)\s+\([^()]+\)",label)
        if match:
            qualified.setdefault(normalize(match.group(1)),[]).append(key)
    for base,keys in qualified.items():
        if base in unique and len(keys)==1:
            unique.pop(base)
    return list(unique.values())

def alias_keys(labels):
    keys={}
    for label in labels:
        keys.setdefault(normalize(label),label)
    mapping={key:key for key in keys}
    merged=merge_label_aliases(keys.values())
    for label in merged:
        match=re.fullmatch(r"(.+?)\s+\([^()]+\)",label)
        if match and normalize(match.group(1)) in keys and keys[normalize(match.group(1))] not in merged:
            mapping[normalize(match.group(1))]=normalize(label)
    return mapping,keys

def album_matches(album,base,combined):
    if not album:
        return True
    # A local "Track EP" or "Track - Single" and its track name are compatible.
    simple=re.sub(r"\s+(?:ep|single)$","",album)
    return simple==base or phrase(album,combined)

def suggest_labels(results,artist,title,album=""):
    """Suggest labels from indexed facts, with primary-catalog and exact-version safeguards."""
    base,version=split_title(title)
    artist_words=set(normalize(artist).split())-JOIN_WORDS
    album_name=normalize(album)
    output=[]
    matches=[]
    ambiguous=False
    for item in results:
        result=dict(item)
        output.append(result)
        domain=domain_for(result.get("url",""))
        if not domain:
            continue
        heading=normalize(result.get("title"))
        details=normalize(result.get("description"))
        combined=heading+" "+details
        title_ok=phrase(base,heading)
        artist_ok=bool(artist_words and artist_words<=set(combined.split()))
        album_ok=album_matches(album_name,base,combined)
        path=urlsplit(result["url"]).path.lower()
        release_page=any(x in path for x in RELEASE_PATHS)
        if not title_ok or not artist_ok or (release_page and not album_ok):
            continue
        heading_version=bool(version and phrase(version,heading))
        # Never pass another explicit mix/version off as this one.
        if version and not heading_version and VERSION_MARKER.search(heading):
            continue
        if version and not phrase(version,combined) and not release_page and VERSION_MARKER.search(details):
            continue
        labels=explicit_labels(result,domain)
        if len(labels)>1:
            ambiguous=True
        if len(labels)!=1:
            continue
        label=labels[0]
        artist_exact=artist_words<=set(heading.split())
        exact=bool(artist_exact and album_ok and (heading_version if version else not VERSION_MARKER.search(heading)))
        # The primary release may omit a track's mix name. It can corroborate an exact
        # track from another domain if the known album is compatible and no other mix is named.
        primary_release=bool(domain in PRIMARY_DOMAINS and release_page and artist_exact and album_ok and not VERSION_MARKER.search(heading))
        result["suggested_label"]=label
        result["label_match"]="exact" if exact else "review"
        matches.append((result,label,domain,exact,primary_release))
    mapping,keys=alias_keys([label for _,label,_,_,_ in matches])
    grouped={}
    for result,label,domain,exact,primary_release in matches:
        key=mapping[normalize(label)]
        # Keep the canonical, qualified label when two sources use base/qualified forms.
        canonical=keys[key]
        group=grouped.setdefault(key,{"label":canonical,"sources":[],"domains":set(),"exact_domains":set(),"primary_domains":set(),"primary_display":False,"results":[]})
        if domain in PRIMARY_DOMAINS and not group["primary_display"]:
            group["label"]=label
            group["primary_display"]=True
        group["results"].append(result)
        group["domains"].add(domain)
        if exact:
            group["exact_domains"].add(domain)
        if domain in PRIMARY_DOMAINS and (exact or primary_release):
            group["primary_domains"].add(domain)
        group["sources"].append({"url":result["url"],"domain":domain,"exact":exact,
                                 "primary":domain in PRIMARY_DOMAINS and (exact or primary_release)})
    proposals=[]
    for group in grouped.values():
        sources=sorted(group["sources"],key=lambda x:(not x["primary"],not x["exact"]))
        # An authoritative catalog plus a different exact track source. A pair of
        # user videos or secondary indexes alone never triggers automatic writing.
        agreement=any(primary!=exact and primary!="beatport.com" and exact!="beatport.com"
                      for primary in group["primary_domains"] for exact in group["exact_domains"])
        # Never use a Beatport value/URL as the automatic source, even if other
        # catalogs agree. Manual proposals can still show the indexed result.
        if agreement:
            permitted=[x for x in sources if x["domain"]!="beatport.com"]
            sources=permitted+[x for x in sources if x["domain"]=="beatport.com"]
            literal=next((x for x in group["results"] if x["url"]==sources[0]["url"]),None)
            if literal:
                values=explicit_labels(literal,sources[0]["domain"])
                if len(values)==1:group["label"]=values[0]
        for result in group["results"]:
            result["suggested_label"]=group["label"]
        proposals.append({"label":group["label"],"sources":sources,"domain_count":len(group["domains"]),
                          "exact_count":len(group["exact_domains"]),"auto_eligible":agreement})
    proposals.sort(key=lambda x:(-x["exact_count"],-x["domain_count"]))
    if ambiguous or len(proposals)!=1:
        for proposal in proposals:
            proposal["auto_eligible"]=False
    return output,proposals
