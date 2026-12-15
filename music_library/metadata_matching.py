"""Conservative ranking; scores are suggestions, never automatic acceptance."""
import re
import unicodedata
from difflib import SequenceMatcher

def normalize(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"\w+", value))

def split_title(value):
    value = str(value or "").strip()
    match = re.search(r"\s*[\[(]([^\])]+)[\])]\s*$|\s+-\s+(.+)$", value)
    if match:
        suffix = match.group(1) or match.group(2)
        if re.search(r"\b(mix|remix|edit|version|dub|remaster(?:ed)?|instrumental|extended|original)\b", suffix, re.I):
            return normalize(value[:match.start()]), normalize(suffix)
    return normalize(value), ""

def duration_seconds(value):
    try:
        parts = str(value).split(":")
        if len(parts) not in (2,3):
            return None
        nums = [int(x) for x in parts]
        if any(x<0 for x in nums) or any(x>=60 for x in nums[1:]):
            return None
        result = 0
        for n in nums:
            result = result*60+n
        return result or None
    except (ValueError,TypeError):
        return None

def rank_tracks(title, artist, duration, release):
    base, version = split_title(title)
    ranked = []
    for track in release.get("tracks", []):
        other, other_version = split_title(track.get("title"))
        similarity = SequenceMatcher(None,base,other).ratio() if base and other else 0
        if similarity < .65:
            continue
        artists = track.get("artists") or release.get("artists") or []
        artist_score = max((SequenceMatcher(None,normalize(artist),normalize(a)).ratio() for a in artists),default=0) if artist else 0
        version_match = version == other_version
        seconds = duration_seconds(track.get("duration"))
        delta = abs(duration-seconds) if isinstance(duration,(int,float)) and duration>0 and seconds else None
        score = 60*similarity+20*artist_score+15*version_match
        if delta is not None:
            score += 5*max(0,1-delta/30)
        conflict = bool(version and other_version and not version_match)
        if conflict:
            score = min(score,49)
        ranked.append({"track":track,"score":round(score,2),"version_conflict":conflict,
                       "version_uncertain":not version_match,"duration_delta":delta,
                       "requires_confirmation":True})
    return sorted(ranked,key=lambda x:x["score"],reverse=True)
