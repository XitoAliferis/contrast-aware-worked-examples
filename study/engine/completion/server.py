"""Loopback study apparatus; optional participant-only HTTPS reverse-proxy mode."""
from pathlib import Path
import argparse, hashlib, importlib, json, mimetypes, os, re, secrets, sys, time, urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from completion.engine import Study, StudyError

def validate_public_options(host, participant_only=False, public_origin=None, participant_local=False):
    """Validate explicit public-mode configuration without trusting proxy headers."""
    if participant_local and not participant_only:
        raise ValueError("Local participant mode requires participant-only routing")
    if bool(participant_only) != (public_origin is not None):
        raise ValueError("--participant-only and --public-origin must be supplied together")
    if not participant_only:
        return None
    if host != "127.0.0.1":
        raise ValueError("Participant-only backend must bind exactly127.0.0.1")
    if not isinstance(public_origin, str) or any(c.isspace() for c in public_origin):
        raise ValueError("Public origin must be an exact HTTPS origin")
    try:
        parsed = urllib.parse.urlsplit(public_origin)
        port = parsed.port
        hostname = parsed.hostname
    except ValueError as error:
        raise ValueError("Invalid public origin") from error
    if participant_local:
        if (parsed.scheme!="http" or hostname!="127.0.0.1" or port is None or not 1<=port<=65535
                or parsed.netloc!="127.0.0.1:"+str(port) or parsed.path or parsed.query or parsed.fragment
                or "?" in public_origin or "#" in public_origin):
            raise ValueError("Local participant origin must be exactly http://127.0.0.1:PORT")
        return public_origin
    if (parsed.scheme != "https" or not hostname or parsed.username is not None
            or parsed.password is not None or parsed.path or "?" in public_origin
            or "#" in public_origin or parsed.query or parsed.fragment):
        raise ValueError("Public origin must be HTTPS with no userinfo, path, query or fragment")
    if (len(hostname)>253 or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", hostname)
            or any(not part or len(part)>63 or part.startswith("-") or part.endswith("-")
                   for part in hostname.split("."))):
        raise ValueError("Public origin requires a valid ASCII DNS host")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Invalid HTTPS port")
    authority = hostname.lower() + ((":"+str(port)) if port not in (None,443) else "")
    return "https://" + authority


def configure_public_mode(server, *, participant_only=False, public_origin=None, participant_local=False):
    """Apply the same validation to a real or isolated fixture HTTP server."""
    origin = validate_public_options(server.server_address[0], participant_only, public_origin, participant_local)
    server.participant_only = bool(participant_only)
    server.participant_local = bool(participant_local)
    server.public_origin = origin
    server.approved_host = urllib.parse.urlsplit(origin).netloc if origin else None
    return server


class Handler(BaseHTTPRequestHandler):
    server_version="CS889Study/0.3"
    def log_message(self,fmt,*args):
        pass  # Do not persist IP addresses or browser identifiers.
    def _participant_only(self):
        return bool(getattr(self.server,"participant_only",False))
    def _guard(self,method):
        if not self._participant_only():
            return
        origin=getattr(self.server,"public_origin",None)
        if not origin:
            raise StudyError("Participant service configuration is incomplete.",503)
        expected=getattr(self.server,"approved_host",None) or urllib.parse.urlsplit(origin).netloc
        hosts=self.headers.get_all("Host",[])
        if len(hosts)!=1 or hosts[0].lower()!=expected:
            raise StudyError("Host is not approved for this service.",421)
        parsed=urllib.parse.urlsplit(self.path)
        if parsed.scheme or parsed.netloc:
            raise StudyError("Relative request targets are required.",400)
        path=parsed.path
        if (path in ("/admin","/admin.html","/admin.js","/api/admin")
                or path.startswith("/api/admin/")):
            raise StudyError("Endpoint not found.",404)
        origins=self.headers.get_all("Origin",[])
        if method=="POST" and (len(origins)!=1 or origins[0]!=origin):
            raise StudyError("The exact configured origin is required." if getattr(self.server,"participant_local",False) else "The exact configured HTTPS origin is required.",403)
    def _checked_session(self):
        sid,token=self._session()
        public=self.server.study.get_session(sid,token)
        if self._participant_only() and public.get("mode") not in ("pilot","main"):
            raise StudyError("Preview is unavailable on this participant service.",403)
        return sid,token,public
    def _session_cookie(self,sid,token):
        return f"cs889_session={sid}.{token}; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if self._participant_only() and not getattr(self.server,"participant_local",False) else "")
    def _headers(self,status=200,kind="application/json; charset=utf-8",cookie=None,attachment=None,extra=None):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","same-origin")
        if self._participant_only() and not getattr(self.server,"participant_local",False): self.send_header("Strict-Transport-Security","max-age=86400")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if cookie: self.send_header("Set-Cookie",cookie)
        if attachment: self.send_header("Content-Disposition",'attachment; filename="'+attachment+'"')
        for key,value in (extra or {}).items(): self.send_header(key,str(value))
        self.end_headers()
    def _json(self,data,status=200,cookie=None):
        self._headers(status,cookie=cookie); self.wfile.write(json.dumps(data,ensure_ascii=False).encode())
    def _cookies(self):
        c=SimpleCookie()
        try: c.load(self.headers.get("Cookie",""))
        except Exception: return {}
        return {k:v.value for k,v in c.items()}
    def _session(self):
        raw=self._cookies().get("cs889_session","")
        if "." not in raw: raise StudyError("No saved session. Please use the researcher-provided session access." if self._participant_only() else "No saved session. Start a preview.",401)
        return raw.split(".",1)
    def _admin(self):
        token=self._cookies().get("cs889_admin","")
        exp=self.server.admin_tokens.get(token,0)
        if exp<time.time(): raise StudyError("Researcher login required.",401)
    def _body(self):
        if not self.headers.get("Content-Type","").startswith("application/json"):
            raise StudyError("JSON requests are required.",415)
        origin=self.headers.get("Origin")
        if not self._participant_only() and origin and urllib.parse.urlsplit(origin).netloc!=self.headers.get("Host"):
            raise StudyError("Cross-origin action rejected.",403)
        try: n=int(self.headers.get("Content-Length","0"))
        except ValueError: raise StudyError("Invalid content length.")
        if n<1 or n>65536: raise StudyError("Request size is invalid.",413)
        try: body=json.loads(self.rfile.read(n))
        except (ValueError,UnicodeDecodeError): raise StudyError("Invalid JSON.")
        if not isinstance(body,dict): raise StudyError("Expected a JSON object.")
        return body
    def _artifact(self,parsed,head_only=False):
        self._admin()
        module=importlib.import_module("completion.deliverables")
        query=urllib.parse.parse_qs(parsed.query)
        artifact_id=query.get("id",[""])[0]
        try: path,label,mime=module.resolve_artifact(artifact_id)
        except (ValueError,FileNotFoundError): raise StudyError("Draft artifact not found.",404)
        size=path.stat().st_size
        try:start,end,partial=module.byte_range(self.headers.get("Range"),size)
        except ValueError:
            self._headers(416,kind=mime,extra={"Content-Range":f"bytes */{size}","Content-Length":0,"Accept-Ranges":"bytes"})
            return
        headers={"Content-Length":max(0,end-start+1) if size else 0,"Accept-Ranges":"bytes"}
        if partial:headers["Content-Range"]=f"bytes {start}-{end}/{size}"
        attachment=path.name if query.get("download",[""])[0]=="1" else None
        self._headers(206 if partial else 200,kind=mime,attachment=attachment,extra=headers)
        if head_only:return
        remaining=end-start+1 if size else 0
        with path.open("rb") as f:
            f.seek(start)
            while remaining:
                data=f.read(min(65536,remaining))
                if not data:break
                self.wfile.write(data);remaining-=len(data)
    def do_HEAD(self):
        try:
            self._guard("HEAD")
            parsed=urllib.parse.urlsplit(self.path)
            if parsed.path=="/api/admin/artifact":return self._artifact(parsed,head_only=True)
            self._headers(404,extra={"Content-Length":0})
        except StudyError as e:self._headers(e.status,extra={"Content-Length":0})
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception:self._headers(500,extra={"Content-Length":0})
    def do_GET(self):
        try:
            self._guard("GET")
            parsed=urllib.parse.urlsplit(self.path); path=parsed.path
            if path=="/api/status":
                status=self.server.study.status()
                if self._participant_only():
                    status["participant_only"]=True
                    status["modes"]=dict(status["modes"],preview=False)
                    status["readiness_message"]="Study sessions open after the required researcher checks."
                return self._json(status)
            if path=="/api/session":
                sid,token,public=self._checked_session(); return self._json(public)
            if path=="/api/admin/deliverables":
                self._admin(); module=importlib.import_module("completion.deliverables")
                return self._json(module.artifact_manifest(self.server.study.release_id))
            if path=="/api/admin/artifact": return self._artifact(parsed)
            if path=="/api/admin":
                self._admin(); return self._json(self.server.study.admin_snapshot())
            if path=="/api/admin/apparatus-review":
                self._admin(); return self._json(self.server.study.admin_apparatus_review())
            if path=="/api/admin/apparatus":
                self._admin(); return self._json(self.server.study.admin_apparatus())
            if path=="/api/admin/case":
                self._admin(); cid=urllib.parse.parse_qs(parsed.query).get("id",[""])[0]
                return self._json(self.server.study.admin_case(cid))
            if path=="/api/admin/export":
                self._admin()
                fmt=urllib.parse.parse_qs(parsed.query).get("format",["json"])[0]
                study = self.server.study
                if fmt=="json":
                    sessions = study.export_sessions()
                    self._headers(attachment="coded_sessions.json")
                    return self.wfile.write(json.dumps({"release_id":study.release_id,"sessions":sessions},indent=2).encode())
                if fmt=="csv":
                    from completion.analysis import participant_csv
                    from completion.export_analysis import analyze_snapshot
                    result = analyze_snapshot(study.bundle, study.state_path)
                    self._headers(kind="text/csv; charset=utf-8",attachment="main_participant_summary.csv")
                    return self.wfile.write(participant_csv(result).encode())
                raise StudyError("Unknown export format.")
            if path=="/api/admin/analysis":
                self._admin()
                from completion.export_analysis import analyze_snapshot
                study = self.server.study
                return self._json(analyze_snapshot(study.bundle, study.state_path))
            if path.startswith("/api/"): raise StudyError("Endpoint not found.",404)
            allowed={"/":"index.html","/index.html":"index.html","/admin":"admin.html","/admin.html":"admin.html",
                     "/app.js":"app.js","/admin.js":"admin.js","/style.css":"style.css"}
            name=allowed.get(path)
            if not name: raise StudyError("Page not found.",404)
            target=ROOT/"completion/static"/name
            if not target.is_file(): raise StudyError("Interface is being prepared.",503)
            self._headers(kind=mimetypes.guess_type(name)[0] or "application/octet-stream")
            self.wfile.write(target.read_bytes())
        except StudyError as e: self._json({"error":str(e)},e.status)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception:
            self._json({"error":"The request could not be completed. Your saved session is unchanged."},500)
    def do_POST(self):
        try:
            self._guard("POST")
            path=urllib.parse.urlsplit(self.path).path
            body=self._body()
            if path=="/api/session":
                if self._participant_only() and body.get("mode","preview") not in ("pilot","main"):
                    raise StudyError("Preview is unavailable on this participant service.",403)
                sid,token,public=self.server.study.create_session(body.get("mode","preview"),body.get("access_code",""))
                return self._json(public,cookie=self._session_cookie(sid,token))
            if path=="/api/action":
                sid,token,_=self._checked_session()
                return self._json(self.server.study.action(sid,token,body))
            if path=="/api/admin/login":
                if not self.server.study.admin_authenticate(body.get("password")):
                    raise StudyError("Researcher access code was not accepted.",403)
                token=secrets.token_urlsafe(32); self.server.admin_tokens[token]=time.time()+8*3600
                return self._json({"ok":True},cookie=f"cs889_admin={token}; Path=/; HttpOnly; SameSite=Strict")
            if path=="/api/admin/apparatus-review":
                self._admin(); return self._json(self.server.study.record_apparatus_review(body))
            if path=="/api/admin/review":
                self._admin(); return self._json(self.server.study.admin_review(body))
            if path=="/api/admin/readiness":
                self._admin(); return self._json(self.server.study.admin_readiness(body))
            raise StudyError("Endpoint not found.",404)
        except StudyError as e: self._json({"error":str(e)},e.status)
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception:
            self._json({"error":"The action could not be saved. Please retry or reload your session."},500)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--host",default="127.0.0.1"); p.add_argument("--port",type=int,default=8899)
    p.add_argument("--state-dir"); p.add_argument("--bundle")
    p.add_argument("--participant-only",action="store_true",
                   help="Expose only participant routes behind the approved HTTPS reverse proxy")
    p.add_argument("--public-origin",help="Exact approved HTTPS origin, without trailing slash; required with participant-only")
    p.add_argument("--participant-local",action="store_true",
                   help="Participant-only loopback HTTP for a supervised laptop; never a public-hosting mode")
    args=p.parse_args()
    if args.participant_local:
        if args.participant_only or args.public_origin: p.error("Use participant-local by itself; do not combine public-host options")
        args.participant_only=True
        args.public_origin="http://127.0.0.1:"+str(args.port)
    try: validate_public_options(args.host,args.participant_only,args.public_origin,args.participant_local)
    except ValueError as error: p.error(str(error))
    study=Study(args.bundle,args.state_dir)
    server=ThreadingHTTPServer((args.host,args.port),Handler); server.study=study; server.admin_tokens={}
    configure_public_mode(server,participant_only=args.participant_only,public_origin=args.public_origin,participant_local=args.participant_local)
    print(json.dumps({"status":"serving","host":args.host,"port":args.port,"release_id":study.release_id,
                      "modes":dict(study.status()["modes"],preview=False) if args.participant_only else study.status()["modes"],
                      "participant_only":args.participant_only,"participant_local":args.participant_local,"public_origin":server.public_origin,
                      "state_dir":str(study.state_dir)}),flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
if __name__=="__main__": main()
