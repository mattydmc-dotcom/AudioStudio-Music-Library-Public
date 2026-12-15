"""Application service for explicit online metadata operations."""
from threading import RLock
from uuid import uuid4
from .discogs_credentials import DiscogsSession
from .metadata_overrides import effective, apply, reset
from .metadata_proposals import compare
from .metadata_matching import rank_tracks

class DiscogsService:
    def __init__(self, catalog, credential_path=None):
        self.catalog = catalog
        self.session = DiscogsSession(credential_path)
        self._lock = RLock()
        self._pending = {}

    def search(self, track_id):
        local = effective(self.catalog, track_id)
        return self.session.provider().search(local["artist"], local["title"])

    def candidates(self, track_id, release_id):
        local = effective(self.catalog, track_id)
        release = self.session.provider().release(release_id)
        matches = rank_tracks(local["title"], local["artist"], local["duration"], release)
        results = []
        with self._lock:
            self._pending.clear()
            for match in matches[:50]:
                proposal = compare(local, release, match["track"])
                identifier = uuid4().hex
                self._pending[identifier] = proposal
                results.append({**match, "proposal":proposal, "proposal_id":identifier})
        return {"release":release, "candidates":results}

    def confirm(self, proposal_id, fields):
        if not isinstance(fields,list) or not all(isinstance(f,str) for f in fields):
            raise ValueError("Selezione campi non valida")
        with self._lock:
            proposal = self._pending.get(proposal_id)
            if proposal is None:
                raise ValueError("Proposta scaduta: ripetere il confronto")
            result = apply(self.catalog, proposal, fields)
            self._pending.clear()
            return result

    def reset(self, track_id, fields):
        with self._lock:
            result = reset(self.catalog, track_id, fields)
            self._pending.clear()
            return result
