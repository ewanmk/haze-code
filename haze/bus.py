"""Tiny pub/sub that feeds the UI's server-sent-event stream."""
import json
import queue
import threading


class Bus:
    def __init__(self):
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q = queue.Queue(maxsize=5000)
        with self.lock:
            self.subs.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def publish(self, kind: str, data: dict | None = None, session: str | None = None):
        msg = json.dumps({"t": kind, "s": session, **(data or {})}, ensure_ascii=False)
        with self.lock:
            subs = list(self.subs)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass


bus = Bus()
