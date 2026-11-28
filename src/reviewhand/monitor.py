"""Live monitoring: a local page that shows what the agent is doing right now.

    python run.py monitor      ->  http://127.0.0.1:8765

The page polls the audit trail once a second and shows every decision and
tool call as it happens. The red button engages the kill switch.
It binds to 127.0.0.1 only.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import audit as A
from .killswitch import KillSwitch
from .showpage import SHOW_PAGE

PAGE = """<!doctype html><meta charset=utf-8><title>ReviewHand monitor</title>
<style>
body{font:14px/1.45 system-ui,sans-serif;margin:0;background:#0f1220;color:#e7e9f3}
header{display:flex;gap:16px;align-items:center;padding:12px 18px;background:#171b30;position:sticky;top:0}
h1{font-size:16px;margin:0;flex:1}
#state{padding:4px 10px;border-radius:12px;background:#2a3158}
button{background:#d7263d;color:#fff;border:0;border-radius:6px;padding:9px 16px;font-weight:700;cursor:pointer}
table{border-collapse:collapse;width:100%}td{padding:5px 10px;border-bottom:1px solid #222845;vertical-align:top}
td.e{white-space:nowrap;font-weight:600}.outcome td{background:#1b2444}.kill_switch td,.error td{background:#4a1420}
.blocked{color:#ff8a8a}.fixed{color:#7be29a}.to_lead{color:#ffd166}.to_author,.to_human{color:#9ab4ff}.cancelled{color:#aaa}
code{color:#c9d1ff;word-break:break-word}
</style>
<header><h1>ReviewHand &middot; live audit trail</h1><span id=chain></span><span id=state>...</span>
<button onclick="fetch('/stop',{method:'POST'})">STOP (kill switch)</button></header>
<table id=t></table>
<script>
let n=0;
async function tick(){
  let r=await (await fetch('/events?after='+n)).json();
  if(r.count<n){n=0;document.getElementById('t').innerHTML='';r=await (await fetch('/events?after=0')).json();}  // a new run started
  document.getElementById('state').textContent=r.stop?'STOPPED':(r.status.state||'idle');
  document.getElementById('chain').textContent=r.chain;
  const t=document.getElementById('t');
  for(const e of r.events){n=e.seq;const tr=t.insertRow(0);tr.className=e.event;
    const d=e.data||{};let label=e.event;if(e.event=='outcome')label='OUTCOME';
    tr.insertCell().textContent=e.seq;tr.insertCell().textContent=e.ts.slice(11,19);
    const c=tr.insertCell();c.className='e '+(d.outcome||'');c.textContent=label+(d.tool?' '+d.tool:'')+(d.outcome?' '+d.outcome:'');
    const x=tr.insertCell();const k=document.createElement('code');k.textContent=JSON.stringify(d);x.appendChild(k);}
}
const safe=()=>tick().catch(()=>{document.getElementById('state').textContent='monitor offline';});
setInterval(safe,1000);safe();
</script>"""


def serve(run_dir: Path, port: int = 8765) -> None:
    run_dir = Path(run_dir)
    audit_path = run_dir / "audit.jsonl"
    kill = KillSwitch(run_dir / "STOP")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body: bytes, ctype: str):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/events"):
                after = int(self.path.split("after=")[-1]) if "after=" in self.path else 0
                ok, count, msg = A.verify(audit_path)
                status = {}
                sf = run_dir / "status.json"
                if sf.exists():
                    try:
                        status = json.loads(sf.read_text(encoding="utf-8"))
                    except ValueError:
                        pass
                body = json.dumps({"events": [e for e in A.read(audit_path) if e["seq"] > after],
                                   "stop": kill.engaged(), "status": status, "count": count,
                                   "chain": f"{count} entries, {msg}"}).encode("utf-8")
                return self._send(body, "application/json")
            page = SHOW_PAGE if self.path.startswith("/show") else PAGE
            return self._send(page.encode("utf-8"), "text/html; charset=utf-8")

        def do_POST(self):
            if self.path == "/stop":
                kill.engage("stop button on the monitor page")
            self._send(b"{}", "application/json")

    print(f"monitor: http://127.0.0.1:{port}  (Ctrl+C to close)")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
