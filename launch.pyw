# Runs Haze Code straight from this folder, for working on it. Normal use: dist/Haze Code.exe.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from haze.__main__ import main

main()
