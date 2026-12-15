import os, sys
from pathlib import Path
ROOT = Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
DATA = ROOT if (ROOT/'portable.flag').exists() else Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'.local/share')))/'AudioStudioMusicLibrary'
