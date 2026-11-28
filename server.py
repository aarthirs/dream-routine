#!/usr/bin/env python3
"""Local-only GitHub sync bridge for Dream Routine. Uses Python standard library."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from pathlib import Path
import base64, json, os, threading

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

def load_env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line=line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            k,v=line.split("=",1)
            os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))

load_env()
OWNER=os.getenv("GITHUB_OWNER","")
REPO=os.getenv("GITHUB_REPO","")
BRANCH=os.getenv("GITHUB_BRANCH","main")
TOKEN=os.getenv("GITHUB_TOKEN","")
DATA_PATH=os.getenv("GITHUB_DATA_PATH","data/study-data.json")
API=f"https://api.github.com/repos/{OWNER}/{REPO}/contents/{DATA_PATH}"
sha_lock=threading.Lock()
current_sha=None

def gh_request(method, payload=None):
    global current_sha
    if not (OWNER and REPO and TOKEN):
        raise RuntimeError("Configure GITHUB_OWNER, GITHUB_REPO and GITHUB_TOKEN in .env")
    headers={"Accept":"application/vnd.github+json","Authorization":f"Bearer {TOKEN}",
             "X-GitHub-Api-Version":"2022-11-28","User-Agent":"Dream-Routine-Local-App"}
    data=json.dumps(payload).encode() if payload is not None else None
    req=Request(API,data=data,headers=headers,method=method)
    try:
        with urlopen(req,timeout=20) as response:
            return json.loads(response.read().decode())
    except HTTPError as e:
        body=e.read().decode(errors="replace")
        if e.code==404: return None
        if e.code==409: raise RuntimeError("GitHub conflict: remote data changed. Reload/sync again.")
        if e.code==401: raise RuntimeError("GitHub rejected the token. Check that it is valid and not expired.")
        if e.code==403: raise RuntimeError("GitHub denied access. Token needs Contents: Read and write for this repository.")
        raise RuntimeError(f"GitHub API error {e.code}: {body[:300]}")
    except URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")

class Handler(SimpleHTTPRequestHandler):
    def _json(self, code, obj):
        raw=json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw))); self.send_header("Cache-Control","no-store")
        self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        if self.path=="/api/data":
            try:
                result=gh_request("GET")
                if result is None: self._json(200,{"configured":True,"exists":False}); return
                content=base64.b64decode(result["content"]).decode("utf-8")
                data=json.loads(content)
                global current_sha
                with sha_lock: current_sha=result["sha"]
                self._json(200,{"configured":True,"exists":True,"data":data})
            except Exception as e: self._json(500,{"error":str(e)})
            return
        if self.path in ("/","/index.html"): self.path="/index.html"
        return super().do_GET()
    def do_POST(self):
        if self.path!="/api/data": self._json(404,{"error":"Not found"}); return
        try:
            length=int(self.headers.get("Content-Length","0"))
            if length>5_000_000: self._json(413,{"error":"Study data payload is too large"}); return
            data=json.loads(self.rfile.read(length).decode("utf-8"))
            content=json.dumps(data,ensure_ascii=False,indent=2)
            with sha_lock:
                existing=gh_request("GET")
                payload={"message":"Update Dream Routine study data","content":base64.b64encode(content.encode()).decode(),"branch":BRANCH}
                if existing: payload["sha"]=existing["sha"]
                result=gh_request("PUT",payload)
                current_sha=result["content"]["sha"]
            self._json(200,{"ok":True,"sha":current_sha})
        except Exception as e: self._json(500,{"error":str(e)})
    def log_message(self, fmt, *args):
        print("%s - %s"%(self.address_string(),fmt%args))

if __name__=="__main__":
    if not TOKEN:
        print("WARNING: GITHUB_TOKEN is not set. Add it to .env before using GitHub sync.")
    print("Dream Routine running at http://127.0.0.1:8788")
    print("GitHub target:", f"{OWNER}/{REPO}", "branch:", BRANCH, "path:", DATA_PATH)
    ThreadingHTTPServer(("127.0.0.1",8788),Handler).serve_forever()
