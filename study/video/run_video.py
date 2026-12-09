"""Serve the film's fictional examples using the original participant interface."""
import argparse
from hashlib import sha256
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parent
DATA = json.loads((ROOT / "demo-fixtures.json").read_text(encoding="utf-8"))
RULES = json.loads((ROOT / "display-rules.json").read_text(encoding="utf-8"))
CLIENT = {name: (ROOT / "client" / name).read_bytes() for name in DATA["source_sha256"]}
for name, expected in DATA["source_sha256"].items():
    if sha256(CLIENT[name]).hexdigest() != expected:
        raise ValueError(f"The original participant interface file has changed: {name}")

STAGES = ("flour", "next", "transfer_intro", "bowl", "debrief", "withdrawn")
INTRO = {"title": "Same Comment, Different Community", "participant_only": True}
SCENES = {
    "baseline": ("baseline", "flour"),
    "contrast": ("contrast", "flour"),
    "part-two": ("contrast", "transfer_intro"),
}
CONTROLS = """<nav aria-label="Video walkthrough controls" style="display:flex;align-items:baseline;flex-wrap:wrap;gap:.4em 1em;padding:.65em 3%;background:#ecf3f1;color:#143f35;border-bottom:1px solid #b9cec8;font:15px/1.45 system-ui,sans-serif">
<strong>Video walkthrough</strong><a href="/?scene=baseline">Flour · baseline</a>
<a href="/?scene=contrast">Flour · contrast-aware</a><a href="/?scene=part-two">Jump to Part 2</a>
</nav>"""


def session(arm, step):
    stage = {"flour": "assisted", "next": "assisted", "bowl": "transfer"}.get(step, step)
    position = {"flour": 2, "next": 3}.get(step, 7)
    assisted = stage == "assisted"
    payload = {
        **RULES,
        "mode": "main",
        "participant_code": "WALKTHROUGH" if stage not in ("debrief", "withdrawn") else "",
        "stage": stage,
        "release": {"id": DATA["release_id"]},
        "interaction_view_token": "VIDEO_WALKTHROUGH",
        "progress": {"current": position, "total": 18, "phase_current": position if assisted else 1,
                     "phase_total": 6 if assisted else 12},
    }
    if stage in ("assisted", "transfer"):
        examples = DATA["sets"][arm][step] if assisted else []
        payload["trial"] = {"case_id": "DEMO_" + step.upper(), "phase": stage,
                            "display": DATA["cases"][step],
                            "examples": [DATA["cards"][key] for key in examples]}
    return {"session": payload}


def advance(step, data):
    action = data.get("action")
    if action == "withdraw":
        return "withdrawn"
    if action == "continue" and step == "transfer_intro":
        return "bowl"
    next_steps = {"flour": "next", "next": "transfer_intro", "bowl": "debrief"}
    if action != "respond" or step not in next_steps or data.get("case_id") != "DEMO_" + step.upper():
        raise ValueError("This reply has already changed. Reload the walkthrough to continue.")
    for name in ("AskCulinary", "Cooking"):
        answer = data.get("answers", {}).get(name, {})
        choice = answer.get("choice")
        if choice not in ("permitted", "not_permitted", "skip"):
            raise ValueError("Choose a judgment for each community.")
        confidence = answer.get("confidence")
        if choice != "skip" and (type(confidence) is not int or not 50 <= confidence <= 100):
            raise ValueError("Enter a whole-number confidence from 50 to 100.")
    return next_steps[step]


class Walkthrough(BaseHTTPRequestHandler):
    def position(self):
        cookies = SimpleCookie()
        cookies.load(self.headers.get("Cookie", ""))
        item = cookies.get("video_position")
        if item:
            arm, _, step = item.value.partition(".")
            if arm in DATA["sets"] and step in STAGES:
                return arm, step
        return SCENES["baseline"]

    def send(self, status, payload, mime="application/json", position=None):
        if isinstance(payload, dict):
            payload = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if position:
            self.send_header("Set-Cookie", "video_position=" + ".".join(position) +
                             "; Path=/; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/status":
            return self.send(HTTPStatus.OK, INTRO)
        if url.path == "/api/session":
            return self.send(HTTPStatus.OK, session(*self.position()))
        if url.path in ("/", "/index.html"):
            scene = parse_qs(url.query).get("scene", [None])[0]
            if scene and scene not in SCENES:
                return self.send(HTTPStatus.NOT_FOUND, {"error": "Unknown walkthrough scene."})
            html = CLIENT["index.html"].decode().replace('<div id="app">', CONTROLS + '<div id="app">')
            return self.send(HTTPStatus.OK, html.encode(), "text/html", SCENES.get(scene))
        if url.path in ("/app.js", "/style.css"):
            mime = "application/javascript" if url.path == "/app.js" else "text/css"
            return self.send(HTTPStatus.OK, CLIENT[url.path[1:]], mime)
        self.send(HTTPStatus.NOT_FOUND, {"error": "Unknown walkthrough page."})

    def do_POST(self):
        if urlsplit(self.path).path != "/api/action":
            return self.send(HTTPStatus.NOT_FOUND, {"error": "Unknown walkthrough action."})
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a JSON action.")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError("Invalid action size.")
            data = json.loads(self.rfile.read(size))
            if data.get("action") == "interaction":
                return self.send(HTTPStatus.OK, {"ok": True, "recorded": False})
            arm, step = self.position()
            step = advance(step, data)
            self.send(HTTPStatus.OK, session(arm, step), position=(arm, step))
        except (ValueError, TypeError, AttributeError) as err:
            self.send(HTTPStatus.BAD_REQUEST, {"error": str(err)})

    def log_message(self, fmt, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=0, type=int, help="local port (default: choose an available port)")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Walkthrough) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/?scene=baseline", flush=True)
        print("Press Ctrl+C here to stop the video walkthrough.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
