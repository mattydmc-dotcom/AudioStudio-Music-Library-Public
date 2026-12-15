"""Optional Windows-user-bound credential storage; never plaintext fallback."""
import ctypes
import os
import tempfile
from pathlib import Path
from ctypes import wintypes

class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

def transform(data, decrypt=False):
    if os.name != "nt":
        raise RuntimeError("Memorizzazione protetta disponibile solo su Windows")
    if not data or len(data)>65536:
        raise ValueError("Credenziale non valida")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = Blob(len(data), buf)
    target = Blob()
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    try:
        if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
            raise OSError("Protezione credenziale Windows non riuscita")
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.memset(buf, 0, len(data))
        if target.pbData:
            ctypes.memset(target.pbData, 0, target.cbData)
            kernel.LocalFree(ctypes.cast(target.pbData, ctypes.c_void_p))

class CredentialStore:
    def __init__(self, path):
        self.path = Path(path)

    def save(self, token):
        if not isinstance(token,str) or not token.strip():
            raise ValueError("Token non valido")
        encrypted = transform(token.strip().encode("utf-8"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary,self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def load(self):
        if not self.path.exists():
            return None
        with self.path.open("rb") as stream:
            encrypted = stream.read(65537)
        return transform(encrypted, decrypt=True).decode("utf-8")

    def clear(self):
        self.path.unlink(missing_ok=True)
