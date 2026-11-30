#!/usr/bin/env python3
"""Bundle the same app and summary into an offline, self-contained preview."""
import json
import base64
import argparse
from pathlib import Path
from server import demo_snapshot
from collector import AVATAR_ROOT, PERSONAS, avatar_url, apply_history_start

ROOT = Path(__file__).parent


def export(snapshot: Path, output: Path) -> Path:
    data = {"snapshot": json.loads(snapshot.read_text()), "demo": demo_snapshot()}
    for dataset in data.values():
        dataset["personas"].sort(key=lambda persona: list(PERSONAS).index(persona["id"]))
        for persona in dataset["personas"]:
            apply_history_start(persona)
            persona["color"] = PERSONAS[persona["id"]][3]
            persona["duty"] = PERSONAS[persona["id"]][2]
            source = avatar_url(persona["id"])
            if source:
                path = AVATAR_ROOT / source.rsplit("/", 1)[1]
                mime = {".png":"image/png", ".webp":"image/webp", ".jpg":"image/jpeg", ".jpeg":"image/jpeg"}[path.suffix]
                persona["avatar"] = f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()
            else:
                persona["avatar"] = None
    embedded = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = (ROOT / "web/index.html").read_text()
    html = html.replace('<link rel="stylesheet" href="/style.css">', "<style>" + (ROOT / "web/style.css").read_text() + "</style>")
    html = html.replace('<script src="/app.js" defer></script>', "")
    html = html.replace("</body>", '<script type="application/json" id="embedded-data">' + embedded + "</script><script>" + (ROOT / "web/app.js").read_text().replace("</script", "<\\/script") + "</script></body>")
    output.write_text(html)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(export(args.snapshot, args.output))
