"""Session credentials with optional Windows-user-bound persistence."""
from threading import RLock
from .discogs_provider import DiscogsProvider
from .credential_store import CredentialStore

class DiscogsSession:
    def __init__(self, path=None):
        self._lock = RLock()
        self._provider = None
        self._verified = False
        self._store = CredentialStore(path) if path is not None else None

    def configure(self, token, remember=False):
        provider = DiscogsProvider(token)
        with self._lock:
            if remember:
                if self._store is None:
                    raise RuntimeError("Archivio credenziali non configurato")
                self._store.save(token)
            elif self._store is not None:
                self._store.clear()
            self._provider = provider
            self._verified = False
            return self.status()

    def restore(self):
        with self._lock:
            if self._store is not None:
                token = self._store.load()
                if token and (self._provider is None or not self._provider.uses_token(token)):
                    self._provider = DiscogsProvider(token)
                    self._verified = False
            return self.status()

    def clear(self):
        with self._lock:
            if self._store is not None:
                self._store.clear()
            self._provider = None
            self._verified = False
            return self.status()

    def status(self):
        with self._lock:
            return {"configured": self._provider is not None,
                    "verified": self._verified,
                    "remembered": self._store is not None and self._store.path.is_file()}

    def verify(self):
        with self._lock:
            provider = self.provider()
            self._verified = False
        result = provider.verify()
        with self._lock:
            if self._provider is not provider:
                raise RuntimeError("Credenziali Discogs cambiate: ripetere la verifica")
            self._verified = result.get("verified") is True
            return self.status()

    def provider(self):
        with self._lock:
            if self._provider is None:
                raise RuntimeError("Configurare il token Discogs nelle impostazioni")
            return self._provider
