"""Start Haze Code's local server.

    python -m haze --window     what Haze Code.exe runs: stops when its window closes
    python -m haze              opens in the browser, stops when the page closes
    python -m haze --no-window  server only (development)
"""
import atexit
import os
import sys
import threading
import time
import traceback
import webbrowser


def main():
    from . import config, window
    if sys.stdout is None or sys.stderr is None:             # no console: keep what would have been printed
        out = open(config.LOGS / "app.log", "w", encoding="utf-8", buffering=1)
        sys.stdout, sys.stderr = sys.stdout or out, sys.stderr or out
    from . import agent, engine, firstrun, mcp, server, tools
    from .bus import bus
    atexit.register(engine.shutdown)
    atexit.register(tools.stop_background)
    atexit.register(mcp.stop_all)
    try:
        httpd = server.serve()
    except OSError:
        window.alert(f"Another program is using port {config.PORT}. Close it, or set HAZE_PORT to a different number.")
        sys.exit(1)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{config.PORT}/"
    print(f"Haze Code on {url}", flush=True)
    firstrun.start()
    if "--no-window" in sys.argv:
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return
    in_window = "--window" in sys.argv
    if not in_window:
        webbrowser.open(url)
    # Quit soon after the window closes (which frees the GPU), but let a running task finish first.
    last_seen, patience = time.time(), 2 if in_window else 20
    while time.time() - last_seen <= patience:
        time.sleep(0.5)
        if (window.is_open() if in_window else bus.subs) or any(s.busy for s in list(agent.sessions.live.values())):
            last_seen = time.time()
    tools.stop_background()
    mcp.stop_all()
    engine.shutdown()
    httpd.shutdown()
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        from .window import alert
        alert(f"Haze Code couldn't start.\n\n{type(e).__name__}: {e}")
        sys.exit(1)
