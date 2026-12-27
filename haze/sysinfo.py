"""What machine the agent is running on, in a few compact lines.

Probed once (PowerShell CIM + nvidia-smi) and cached for a day, so startup stays fast.
"""
import ctypes
import json
import platform
import shutil
import subprocess
import time

from . import config

_CACHE = config.CACHE / "sysinfo.json"
NO_WINDOW = 0x08000000 if platform.system() == "Windows" else 0

_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$cs=Get-CimInstance Win32_ComputerSystem; $cpu=Get-CimInstance Win32_Processor | Select-Object -First 1
$os=Get-CimInstance Win32_OperatingSystem; $mem=Get-CimInstance Win32_PhysicalMemory
$disk=Get-PSDrive C
[pscustomobject]@{
 os=$os.Caption; build=$os.BuildNumber; arch=$os.OSArchitecture
 cpu=$cpu.Name.Trim(); cores=$cpu.NumberOfCores; threads=$cpu.NumberOfLogicalProcessors
 ram_gb=[math]::Round($cs.TotalPhysicalMemory/1GB); ram_speed=($mem | Select-Object -First 1).Speed
 ram_type=($mem | Select-Object -First 1).SMBIOSMemoryType
 board="$($cs.Manufacturer) $($cs.Model)"
 disk_free_gb=[math]::Round($disk.Free/1GB)
 ps=$PSVersionTable.PSVersion.ToString()
} | ConvertTo-Json -Compress
"""

_RAM_TYPES = {26: "DDR4", 34: "DDR5", 24: "DDR3", 35: "LPDDR5"}


def _run(cmd, timeout=20):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
        return out.stdout.strip()
    except Exception:
        return ""


def gpu_live() -> list[dict]:
    """Current GPU memory (MiB). Empty list without an NVIDIA GPU."""
    if not shutil.which("nvidia-smi"):
        return []
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free,compute_cap",
                "--format=csv,noheader,nounits"], 10)
    gpus = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5:
            gpus.append({"name": parts[0], "total": int(parts[1]), "used": int(parts[2]),
                         "free": int(parts[3]), "cc": parts[4]})
    return gpus


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong) for n in ("total", "free", "page_total", "page_free", "v_total", "v_free", "ext")]


def ram_free_gb() -> float:
    if platform.system() != "Windows":
        return 999.0
    st = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return st.free / 1024 ** 3


def _version(cmd):
    out = _run(cmd, 8)
    return out.splitlines()[0].strip() if out else ""


def probe() -> dict:
    info = {}
    if platform.system() == "Windows":
        raw = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS], 40)
        try:
            info = json.loads(raw)
        except Exception:
            info = {}
    info.setdefault("os", platform.platform())
    info["gpus"] = gpu_live()
    info["python"] = _user_python()
    info["node"] = _version(["node", "--version"]) if shutil.which("node") else ""
    info["git"] = bool(shutil.which("git"))
    info["rg"] = bool(shutil.which("rg"))
    info["pwsh"] = bool(shutil.which("pwsh"))
    info["probed"] = time.time()
    return info


def _user_python() -> str:
    """The Python the user's own commands would get, which isn't the one inside the packaged app."""
    try:
        out = subprocess.run(["python", "--version"], capture_output=True, text=True, timeout=10,
                             creationflags=0x08000000).stdout
        return out.split()[1] if out.startswith("Python ") else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def get(refresh=False) -> dict:
    if not refresh:
        try:
            data = json.loads(_CACHE.read_text(encoding="utf-8"))
            if time.time() - data.get("probed", 0) < 86400:
                return data
        except Exception:
            pass
    data = probe()
    try:
        _CACHE.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass
    return data


def physical_cores() -> int:
    return int(get().get("cores") or 4)


def summary(info: dict | None = None) -> str:
    """Three short lines for the system prompt."""
    i = info or get()
    ram_type = _RAM_TYPES.get(i.get("ram_type"), "")
    ram = f"{i.get('ram_gb', '?')} GB {ram_type}{'-' + str(i['ram_speed']) if i.get('ram_speed') else ''}".strip()
    gpus = ", ".join(f"{g['name']} ({round(g['total'] / 1024)} GB VRAM)" for g in i.get("gpus", [])) or "no NVIDIA GPU"
    shell = "PowerShell 7 (pwsh)" if i.get("pwsh") else f"Windows PowerShell {i.get('ps', '5.1')}"
    tools = [f"Python {i['python']}"] if i.get("python") else []
    if i.get("node"):
        tools.append(f"Node {i['node'].lstrip('v')}")
    if i.get("git"):
        tools.append("Git")
    if i.get("rg"):
        tools.append("ripgrep")
    return (
        f"OS: {i.get('os', '?')} build {i.get('build', '?')} ({i.get('arch', 'x64')}). Shell: {shell}.\n"
        f"CPU: {i.get('cpu', '?')} ({i.get('cores', '?')} cores / {i.get('threads', '?')} threads). "
        f"RAM: {ram}. GPU: {gpus}.\n"
        f"Disk C: {i.get('disk_free_gb', '?')} GB free. Installed: {', '.join(tools) or 'no developer tools found'}."
    )


if __name__ == "__main__":
    print(summary(get(refresh=True)))
