"""Launch the participant site locally with fresh, in-memory preview sessions."""
import argparse
from contextlib import contextmanager
import copy
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from completion.engine import Study, StudyError, digest, now
from completion.server import Handler

BASE = Path(__file__).resolve().parent
MATERIALS = BASE / "materials"
CONDITIONS = ("baseline", "contrast_aware")


def load_study():
    """Map the submitted public stimuli onto the deployed engine's trial representation."""
    packet = json.loads((MATERIALS / "stimuli.json").read_text(encoding="utf-8"))
    types = json.loads((MATERIALS / "transfer_reply_types.json").read_text(encoding="utf-8"))
    cases = {}
    for phase in ("practice", "assisted", "transfer", "selection_bank"):
        for case in packet[phase]:
            cases[case["case_id"]] = case.copy()
    for cid, reply_type in types.items():
        cases[cid]["reply_type"] = reply_type
    groups = {p: [row["case_id"] for row in packet[p]] for p in ("assisted", "transfer")}
    if set(groups["transfer"]) != types.keys():
        raise ValueError("Transfer reply types must cover every transfer trial.")
    rules = {}
    for community, clauses in packet["rules"].items():
        rules[community] = {"clauses": [dict(c, display_text=c["text"]) for c in clauses]}
    return {
        "release_id": packet["release_id"], "version": "local-preview",
        "title": "Same Comment, Different Community", "cases": cases, "groups": groups,
        "rules": {"communities": rules, "task_definition": {
            "scope_conventions": packet["task_scope"], "study_interpretations": packet["study_interpretations"]
        }},
        "practice_ids": [row["case_id"] for row in packet["practice"]],
        "settings": {"transfer_ordering": "no_three_same_reply_type_v1"},
        "card_sets": {arm: {case["case_id"]: case["examples_by_method"][arm]
                            for case in packet["assisted"]} for arm in CONDITIONS},
    }


class LocalPreview(Study):
    def __init__(self, condition, profile, as_administered=False):
        self.bundle = load_study()
        self.release_id = self.bundle["release_id"]
        self.condition = condition
        self.info_dir = MATERIALS / "as_administered" if as_administered else MATERIALS
        self.materials_path = self.info_dir / (profile + ".txt")
        self.lock = RLock()
        self.records = {"sessions": {}, "allocation_blocks": {}, "audit": []}
        self.apparatus_sha256 = self.current_apparatus()

    def current_apparatus(self):
        files = ("run_study.py", "completion/engine.py", "completion/server.py",
                 "completion/static/index.html", "completion/static/app.js", "completion/static/style.css",
                 "materials/stimuli.json", "materials/transfer_reply_types.json", "materials/debrief.txt")
        fingerprints = {file: sha256((BASE / file).read_bytes()).hexdigest() for file in files}
        fingerprints["active_debrief"] = sha256((self.info_dir / "debrief.txt").read_bytes()).hexdigest()
        return digest(fingerprints)

    @contextmanager
    def transaction(self, write=True):
        with self.lock:
            records = copy.deepcopy(self.records) if write else self.records
            yield records
            if write:
                self.records = records

    def information(self):
        return self.materials_path.read_text(encoding="utf-8")

    def debrief_information(self):
        return (self.info_dir / "debrief.txt").read_text(encoding="utf-8")

    def readiness(self, state, at=None):
        return {"pilot_ready": False, "main_ready": False}

    def status(self):
        arm = self.condition.replace("_", " ")
        return {"title": self.bundle["title"],
                "modes": {"preview": True, "pilot": False, "main": False},
                "readiness_message": f"Local preview · {arm}. Leave the session access code blank."}

    def create_session(self, mode="preview", access_code=""):
        if mode != "preview":
            raise StudyError("This local site runs preview sessions only.", 403)
        return super().create_session("preview")

    def _allocate(self, state, session):
        if self.condition == "random":
            return super()._allocate(state, session)
        session["condition"] = self.condition
        session["assignment"] = {"condition": self.condition, "method": "instructor preview"}
        session["assigned_utc"] = now()


class PreviewHandler(Handler):
    """Reuse the deployed participant HTTP routes, restricted to the loopback preview."""
    def _guard(self, method):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if self.headers.get_all("Host") != [urlsplit(origin).netloc]:
            raise StudyError("Use the local URL printed in the terminal.", 403)
        routes = {"GET": {"/", "/index.html", "/app.js", "/style.css", "/api/status", "/api/session"},
                  "POST": {"/api/session", "/api/action"}}
        if urlsplit(self.path).path not in routes.get(method, set()):
            raise StudyError("Page not found.", 404)
        if method == "POST" and self.headers.get_all("Origin") != [origin]:
            raise StudyError("Open the preview from its local URL.", 403)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8899, help="HTTP port (0 selects an available port)")
    parser.add_argument("--condition", choices=(*CONDITIONS, "random"), default="random")
    parser.add_argument("--profile", choices=("own_browser", "shared_windows"), default="own_browser")
    parser.add_argument("--as-administered", action="store_true", help="use the original information letter and debrief")
    args = parser.parse_args()
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler)
    except (OSError, OverflowError) as error:
        parser.exit(1, f"Could not open port {args.port}: {error}. Try --port 0.\n")
    with httpd:
        httpd.study = LocalPreview(args.condition, args.profile, args.as_administered)
        print(f"Open http://127.0.0.1:{httpd.server_port}/  (Ctrl+C to stop)", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
