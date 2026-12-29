"""Build dist/Haze Code (the app folder), dist/Haze Code.zip (the same folder) and dist/Haze Code Setup.exe (its installer).

    python scripts/build_exe.py [output folder]

The folder holds a small exe, the app's own files and a trimmed copy of the Python running this script, so the
PC it runs on needs neither Python nor any packages. Everything lies there in plain sight: an exe that carries
other programs inside itself and unpacks them is what made Windows Defender suspicious. The installer is an ordinary Inno
Setup one (installer.iss); without Inno Setup on the PC (winget install JRSoftware.InnoSetup) it is left out. The window is window.cs around WebView2, the web view built into Windows 11.
webview2/ holds Microsoft's two connector files for it. The C# compiler comes with Windows.
"""
import ast
import io
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = Path(sys.base_prefix)
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
DLLS = ["_ssl.pyd", "_socket.pyd", "select.pyd", "_ctypes.pyd", "_hashlib.pyd", "_queue.pyd", "_bz2.pyd", "_lzma.pyd",
        "unicodedata.pyd", "libcrypto-3.dll", "libssl-3.dll", "libffi-8.dll"]
SKIP = {"test", "tests", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip", "lib2to3", "site-packages", "venv",
        "pydoc_data", "pydoc.py", "doctest.py", "distutils", "sqlite3", "dbm", "curses", "unittest", "msilib", "wsgiref",
        "xmlrpc", "asyncio", "multiprocessing", "_pydecimal.py", "__pycache__", "__phello__"}


def add(z, name, data):
    z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED, 9)     # same input, same hash


def stdlib() -> bytes:
    lib, buf = PY / "Lib", io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(buf, "w") as z:
        out = Path(tmp) / "m.pyc"
        for f in sorted(lib.rglob("*.py")):
            rel = f.relative_to(lib)
            if SKIP & set(rel.parts):
                continue
            py_compile.compile(str(f), str(out), dfile=str(rel), doraise=True, optimize=2,
                               invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
            z.writestr(zipfile.ZipInfo(rel.with_suffix(".pyc").as_posix(), (2026, 1, 1, 0, 0, 0)), out.read_bytes())
    return buf.getvalue()


def payload() -> bytes:
    tag, buf = f"python{sys.version_info.major}{sys.version_info.minor}", io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in ("pythonw.exe", f"{tag}.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
            add(z, f"runtime/{f}", (PY / f).read_bytes())
        for f in DLLS:
            add(z, f"runtime/{f}", (PY / "DLLs" / f).read_bytes())
        add(z, "runtime/PYTHON-LICENSE.txt", (PY / "LICENSE.txt").read_bytes())
        add(z, f"runtime/{tag}.zip", stdlib())
        add(z, f"runtime/{tag}._pth", f"{tag}.zip\n.\n..\n")         # look here and nowhere else
        for folder in ("haze", "ui"):
            for f in sorted((ROOT / folder).rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    add(z, f.relative_to(ROOT).as_posix(), f.read_bytes())
        for f in sorted((ROOT / "scripts" / "webview2").iterdir()):
            add(z, f"window/{f.name}", f.read_bytes())
        add(z, "README.md", (ROOT / "README.md").read_bytes())
    return buf.getvalue()


def check(data):
    """Import every module, including the ones used only now and then, with the packaged Python itself."""
    names = set()
    for f in (ROOT / "haze").glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names.add(node.module)
        if f.stem != "__main__":
            names.add(f"haze.{f.stem}" if f.stem != "__init__" else "haze")
    code = "import importlib, ssl, encodings.idna\nfor n in %r: importlib.import_module(n)\nssl.create_default_context()" % sorted(names)
    with tempfile.TemporaryDirectory() as tmp:
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp)
        r = subprocess.run([str(Path(tmp) / "runtime" / "pythonw.exe"), "-B", "-c", code], capture_output=True, text=True,
                           env={**os.environ, "HAZE_HOME": str(Path(tmp) / "home")}, timeout=60)
    if r.returncode:
        sys.exit("The packaged app can't start:\n" + r.stderr)
    print(f"checked: {len(names)} modules load")


def version() -> str:
    return re.search(r'^VERSION = "([\d.]+)"', (ROOT / "haze" / "config.py").read_text(encoding="utf-8"), re.M).group(1)


def compile_window(exe: Path, change=lambda source: source):
    with tempfile.TemporaryDirectory() as tmp:
        cs = Path(tmp) / "window.cs"
        source = (ROOT / "scripts" / "window.cs").read_text(encoding="utf-8")
        cs.write_text(change(source).replace("@VERSION@", version()), encoding="utf-8")
        r = subprocess.run([str(CSC), "/nologo", "/target:winexe", "/optimize+", "/platform:x64", f"/out:{exe}",
                            f"/win32icon:{ROOT / 'ui' / 'icon.ico'}", f"/win32manifest:{ROOT / 'scripts' / 'app.manifest'}",
                            "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                            f"/r:{ROOT / 'scripts' / 'webview2' / 'Microsoft.Web.WebView2.Core.dll'}",
                            "/r:C:\\Windows\\Microsoft.NET\\Framework64\\v4.0.30319\\System.Runtime.dll", str(cs)],
                           capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)


def installer(out: Path) -> str:
    tools = [Path(os.environ.get(v, "")) / sub / "Inno Setup 6" / "ISCC.exe" for v, sub in
             (("LOCALAPPDATA", "Programs"), ("ProgramFiles(x86)", ""), ("ProgramFiles", ""))]
    iscc = next((t for t in tools if t.is_file()), None)
    if not iscc:
        return "no installer: Inno Setup 6 isn't on this PC (winget install JRSoftware.InnoSetup)"
    r = subprocess.run([str(iscc), "/Qp", f"/DVersion={version()}", f"/DRoot={ROOT}", f"/DOut={out}", str(ROOT / "scripts" / "installer.iss")],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit("The installer couldn't be built:\n" + r.stdout + r.stderr)
    setup = out / "Haze Code Setup.exe"
    return f"{setup}  {setup.stat().st_size / 1e6:.1f} MB" + ("\n" + r.stdout.strip() if "Warning" in r.stdout else "")


def main():
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "dist"
    data, app = payload(), out / "Haze Code"
    check(data)
    fresh = out / "Haze Code.new"
    shutil.rmtree(fresh, ignore_errors=True)
    zipfile.ZipFile(io.BytesIO(data)).extractall(fresh)
    compile_window(fresh / "Haze Code.exe")
    if app.exists():
        try:
            app.rename(out / "Haze Code.old")            # Windows refuses this while the app is open
        except OSError:
            sys.exit(f"Close Haze Code first: {app} is in use. The new build is in {fresh}.")
    fresh.rename(app)
    shutil.rmtree(out / "Haze Code.old", ignore_errors=True)
    files = sorted(f for f in app.rglob("*") if f.is_file())
    with zipfile.ZipFile(out / "Haze Code.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            z.write(f, f.relative_to(out))
    print(f"{app}  {sum(f.stat().st_size for f in files) / 1e6:.1f} MB in {len(files)} files, "
          f"zip {(out / 'Haze Code.zip').stat().st_size / 1e6:.1f} MB, version {version()}")
    print(installer(out))


if __name__ == "__main__":
    main()
