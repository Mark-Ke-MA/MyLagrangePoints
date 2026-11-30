#!/usr/bin/env python3
"""Loopback-only dashboard. Serves exported summaries, never persona homes."""
import argparse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

from collector import PERSONAS, AVATAR_ROOT, AVATAR_EXTENSIONS, memory_window, unknown_persona

WEB = Path(__file__).parent / "web"
# Serve preserves the browser Host header when proxying to this loopback port.
# Keep the owner-confirmed host exact; do not trust every ts.net hostname.
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "homehost.example.ts.net"}


def demo_turn_lengths(snapshot):
    end = snapshot['personas'][0]['day']
    start = datetime.fromisoformat(end).replace(tzinfo=timezone.utc)-timedelta(days=90)
    personas = []
    for person, (identity, (name, _, _, color)) in enumerate(PERSONAS.items()):
        if identity == 'tester':
            continue
        points = []
        for i in range(900):
            stamp = start+timedelta(hours=i*2.4, minutes=person*9)
            user = round(20+200*abs(math.sin(i*.37+person))**3)
            assistant = round(40+1600*abs(math.sin(i*.17+person))**5)
            if i % 113 == 0:
                assistant *= 12
            points.append({'timestamp': stamp.isoformat(), 'memory_date': stamp.date().isoformat(),
                           'user_chars': user, 'assistant_chars': assistant, 'total_chars': user+assistant,
                           'user_messages': 1, 'assistant_messages': 1, 'time_precision': 'second'})
        personas.append({'id': identity, 'name': name, 'color': color, 'connected': True,
                         'points': points, 'quality': {'included_messages': 1800,
                         'cutoff_messages': 2, 'gaps': 0}})
    return {'schema': 1, 'generated_at': snapshot['generated_at'], 'before_memory_day': end,
            'personas': personas}


def demo_snapshot() -> dict:
    now = datetime.now(timezone.utc)
    day, _ = memory_window(now, "Europe/London", "03:00:00")
    current = datetime.fromisoformat(day).date()
    personas = []
    for index, identity in enumerate(PERSONAS):
        persona = unknown_persona(identity)
        persona.update(connected=True, reason=None, sampled_at=now.isoformat(), gui_sampled_at=now.isoformat(),
                       generation={"system":3, "pathway":3, "coding":2, "research":4, "life":1, "tester":6}[identity], day=day, timezone="Europe/London", boundary="03:00:00")
        persona["components"] = {
            "runtime": {"status": "passed", "gui_phase": "running", "binding_matches": True},
            "memory": {"enabled": identity != "tester", "status": "passed", "through": (current-timedelta(days=1)).isoformat(), "pending_days": []},
            "backup": {"enabled": identity != "tester", "status": "skipped", "reason": "weekly_snapshot_already_delivered",
                       "last_success_at": (now-timedelta(hours=8, minutes=index*11)).isoformat(), "pending": False, "coverage": "complete"},
            "cleanup": {"enabled": True, "status": "passed", "unresolved_deletes": 0},
        }
        persona["details"] = {"backend_version": "示例版本", "release": "演示制品", "thread_id": "演示标识",
                              "maintenance_status": "passed", "active_component": None, "retry_count": 0,
                              "next_retry_at": None, "last_maintenance_at": (now-timedelta(minutes=20)).isoformat(), "platforms": []}
        if identity != "tester":
            for offset in range(90):
                date = current-timedelta(days=89-offset)
                count = max(0, round(21+index*6+18*math.sin(offset*.29+index*1.3)+10*math.cos(offset*.71+index)+offset*.16))
                if offset % (17+index) == 0:
                    count = 0
                if offset == 57 and identity == "research":
                    continue  # A genuine gap: the chart must not draw a zero.
                persona["history"].append({"date": date.isoformat(), "count": count,
                                           "kind": "provisional" if offset == 89 else "complete"})
        personas.append(persona)
    # Distinct states exercise the UI without alleging a production failure.
    coding = next(persona for persona in personas if persona["id"] == "coding")
    coding["components"]["backup"].update(status="failed", reason="示例：备份交付失败", pending=True)
    coding["details"].update(retry_count=1, next_retry_at=(now+timedelta(minutes=5)).isoformat())
    personas[5]["sampled_at"] = (now-timedelta(minutes=12)).isoformat()
    personas[5]["gui_sampled_at"] = personas[5]["sampled_at"]
    result = {"schema": 1, "mode": "demo", "source_label": "演示数据 · 全部为合成示例", "generated_at": now.isoformat(),
            "host": {"name": "HomeHost", "disk_free_bytes": 83*1024**3, "disk_total_bytes": 228*1024**3, "backupvolume": "mounted"},
            "personas": personas, "collection_ms": None}

    result["turn_lengths"] = demo_turn_lengths(result)
    return result


def handler(snapshot: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_request(self, code="-", size="-"):
            # Fifteen-second refreshes need no persistent access log.
            if isinstance(code, int) and code >= 400:
                super().log_request(code, size)

        def do_GET(self):
            host = self.headers.get("Host", "").split(":", 1)[0].lower().rstrip(".")
            if host not in ALLOWED_HOSTS:
                self.send_error(403, "Host not allowed")
                return
            route = urlsplit(self.path).path
            try:
                if route == "/api/summary":
                    payload = snapshot.read_bytes()
                    content_type = "application/json; charset=utf-8"
                elif route == "/api/demo":
                    payload = json.dumps(demo_snapshot(), ensure_ascii=False).encode()
                    content_type = "application/json; charset=utf-8"
                elif route in {"/", "/index.html", "/app.js", "/style.css"}:
                    path = WEB / ("index.html" if route == "/" else route[1:])
                    payload = path.read_bytes()
                    content_type = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}[path.suffix] + "; charset=utf-8"
                elif route in {f"/avatars/{identity}{extension}" for identity in PERSONAS for extension in AVATAR_EXTENSIONS}:
                    path = AVATAR_ROOT / route.rsplit("/", 1)[1]
                    if not path.is_file():
                        self.send_error(404)
                        return
                    payload = path.read_bytes()
                    content_type = {".png":"image/png", ".webp":"image/webp", ".jpg":"image/jpeg", ".jpeg":"image/jpeg"}[path.suffix]
                else:
                    self.send_error(404)
                    return
                status = 200
            except OSError:
                payload = b'{"error":"Snapshot unavailable; run collector first"}'
                content_type, status = "application/json", 503
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--snapshot", type=Path, default=Path.home() / ".codex-observatory/data/snapshot.json")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.snapshot)) as server:
        print(f"Local: http://127.0.0.1:{args.port}/", flush=True)
        server.serve_forever()
