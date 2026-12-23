"""Read-only loopback UI. No external assets, telemetry or public network access."""
from __future__ import annotations
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import asdict
from pathlib import Path
from .index import Index
from .generate import answer

HTML = r"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DocLens — Your local knowledge base</title>
<style>
:root{--bg:#0a101c;--card:#121d2c;--line:#25344a;--fg:#eaf1fe;--muted:#9baec8;--accent:#72e1c2;--blue:#84aefb}
*{box-sizing:border-box}body{margin:0;background:#111318;padding:18px 6vw;display:flex;justify-content:space-between;align-items:center;background:#0b1320cc}
.brand{font-weight:750;font-size:23px;letter-spacing:-.7px}.brand span{color:var(--accent)}
.badge{border:1px solid #275a50;color:var(--accent);font-size:12px;border-radius:99px;padding:6px 12px;background:#102b2c}
main{max-width:1100px;margin:auto;padding:40px 22px 60px}
.eyebrow{text-transform:uppercase;letter-spacing:2.5px;color:var(--accent);font-size:11px;font-weight:700}
h1{font-size:clamp(30px,5vw,52px);line-height:1.12;letter-spacing:-2px;margin:12px 0}
.intro{color:var(--muted);max-width:650px;margin:10px 0 27px}
.stats{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 24px}
.stat{border:1px solid var(--line);border-radius:12px;background:var(--card);min-width:130px;padding:13px 17px}
.stat strong{display:block;font-size:24px}.stat span{font-size:12px;color:var(--muted)}
.card{background:var(--card);border:1px solid var(--line);border-radius:17px;padding:24px;box-shadow:0 18px 60px #0003}
form{display:flex;flex-direction:column;gap:12px}
label{font-weight:650;font-size:13px}textarea,input,select{width:100%;color:var(--fg);background:#0b1422;border:1px solid #35435b;border-radius:10px;padding:12px;font:inherit}
textarea{min-height:96px;resize:vertical}textarea:focus,input:focus,select:focus{outline:2px solid var(--accent);outline-offset:1px}
.controls{display:grid;grid-template-columns:1fr 110px 170px;gap:12px;align-items:end}
button{color:#071813;font:inherit;font-weight:750;border:0;border-radius:10px;background:var(--accent);padding:13px;cursor:pointer}
button:disabled{opacity:.5;cursor:wait}
.actions{display:flex;gap:10px}.secondary{background:#1f3045;color:var(--fg);border:1px solid var(--line)}
.examples{color:var(--muted);font-size:12px;margin:8px 0 0}.example{color:var(--blue);cursor:pointer;text-decoration:underline;background:none;border:0;padding:0;font-weight:500}
#status{font-size:13px;color:var(--muted);margin:15px 0}
.layout{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:16px;margin-top:18px;align-items:start}
h2{font-size:18px;margin:0 0 15px}.answer{white-space:pre-wrap;overflow-wrap:anywhere}
.source{background:#0b1422;border:1px solid var(--line);border-radius:11px;padding:14px;margin-top:10px}
.source summary{cursor:pointer;font-weight:650;overflow-wrap:anywhere}.loc{color:var(--accent);font-size:12px}.passage{white-space:pre-wrap;overflow-wrap:anywhere;color:#c4d3e6;font-size:13px}
.note{color:#f8c986;font-size:13px;margin-top:14px}.empty{color:var(--muted)}
footer{margin-top:25px;color:var(--muted);font-size:12px}
@media(max-width:750px){.layout{grid-template-columns:1fr}.controls{grid-template-columns:1fr 1fr}.controls>div:first-child{grid-column:1/-1}main{padding-top:25px}.card{padding:17px}header{padding:12px 18px}}
</style></head>
<body>
<header><div class="brand">Doc<span>Lens</span></div><div class="badge">● LOCAL DOCUMENT INDEX</div></header>
<main>
<div class="eyebrow">Doclens Local Rag</div>
<h1>Document Search</h1>
<p class="intro">Search the documents you've chosen to index. Every result includes a precise file and location, so you can verify the evidence yourself.</p>
<div class="stats"><div class="stat"><strong id="docCount">–</strong><span>Documents</span></div><div class="stat"><strong id="chunkCount">–</strong><span>Passages</span></div><div class="stat"><strong id="engine">Local</strong><span>Answer engine</span></div></div>
<div class="card">
<form id="form">
<label for="q">Ask a question or search for a phrase</label>
<textarea id="q" maxlength="800" placeholder="What does the policy say about application deadlines?" required></textarea>
<div class="controls"><div><label for="filter">File filter (optional)</label><input id="filter" placeholder="e.g. admissions.md"></div><div><label for="limit">Sources</label><select id="limit"><option>3</option><option selected>6</option><option>10</option></select></div><div><label>Retrieve</label><div class="actions"><button id="ask" type="submit">Ask →</button><button id="search" type="button" class="secondary">Search</button></div></div></div>
</form>
</div>
<div id="status" role="status" aria-live="polite">Ready. Your documents remain in the local index.</div>
<div class="layout"><section class="card"><h2>Answer</h2><div id="answer" class="answer empty">Ask a question to retrieve cited passages.</div><div id="note" class="note"></div></section>
<section class="card"><h2>Source evidence <span id="sourceCount" class="loc"></span></h2><div id="sources" class="empty">Retrieved citations will appear here.</div></section></div>
<footer>DocLens 1.0 · SQLite FTS5 / BM25 · No telemetry or third-party assets. Default answers are verbatim document excerpts, not an LLM summary. The index stores document text locally; choose non-sensitive files and don't publish the database.</footer>
</main>
<script>
const el=id=>document.getElementById(id);
async function stats(){
 try{const s=await (await fetch('/api/stats')).json();el('docCount').textContent=s.documents;el('chunkCount').textContent=s.chunks;el('engine').textContent=s.engine==='extractive'?'Extractive':'Ollama';}catch(e){el('status').textContent='Could not load index stats.';}
}
function render(data,mode){
 el('answer').className='answer';
 el('answer').textContent=mode==='search'?'Search results are ranked by relevance. Open any source to see its passage.':data.answer;
 el('note').textContent=data.note||'';
 const root=el('sources');root.replaceChildren();root.className='';
 const sources=data.sources||[];el('sourceCount').textContent='('+sources.length+')';
 if(!sources.length){root.textContent='No matching passages.';return;}
 for(const s of sources){
   const d=document.createElement('details');d.className='source';
   const summary=document.createElement('summary');summary.textContent='['+s.citation+'] '+s.filename;
   const loc=document.createElement('div');loc.className='loc';loc.textContent=s.location+' · matches: '+(s.matched_terms||[]).join(', ');
   const text=document.createElement('p');text.className='passage';text.textContent=s.text;
   d.append(summary,loc,text);root.append(d);
 }
}
async function run(mode){
 const q=el('q').value.trim();if(!q){el('q').focus();return;}
 el('ask').disabled=el('search').disabled=true;el('status').textContent='Retrieving evidence…';
 const t=performance.now();
 try{const response=await fetch('/api/'+mode,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:q,limit:Number(el('limit').value),file:el('filter').value.trim()})});
 const data=await response.json();if(!response.ok)throw Error(data.error||'Request failed');
 render(data,mode);el('status').textContent='Completed in '+((performance.now()-t)/1000).toFixed(2)+'s · '+(data.engine||'local search');
 }catch(e){el('status').textContent=e.message;el('answer').textContent='Unable to answer.';el('note').textContent='';el('sources').replaceChildren();el('sourceCount').textContent='';}
 finally{el('ask').disabled=el('search').disabled=false;}
}
el('form').addEventListener('submit',e=>{e.preventDefault();run('ask')});el('search').addEventListener('click',()=>run('search'));
document.querySelectorAll('.example').forEach(b=>b.addEventListener('click',()=>{el('q').value=b.textContent;run('ask')}));
stats();
</script></body></html>"""

def handler_for(db:Path,port:int,model=None,offline_confirmed=False):
    class Handler(BaseHTTPRequestHandler):
        def allowed(self):
            host=self.headers.get("Host","")
            if host not in (f"127.0.0.1:{port}",f"localhost:{port}"):
                return False
            origin=self.headers.get("Origin")
            return origin is None or origin in (f"http://127.0.0.1:{port}",f"http://localhost:{port}")
        def send_data(self,data,status=200,mime="application/json; charset=utf-8"):
            if isinstance(data,dict):
                data=json.dumps(data,ensure_ascii=False).encode("utf-8")
            elif isinstance(data,str):
                data=data.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if not self.allowed():
                return self.send_data({"error":"Only the local origin is allowed."},403)
            if self.path=="/":
                return self.send_data(HTML,mime="text/html; charset=utf-8")
            if self.path=="/api/stats":
                result=Index(db).stats()
                result["engine"]="ollama" if model and offline_confirmed else "extractive"
                return self.send_data(result)
            return self.send_data({"error":"Not found"},404)
        def do_POST(self):
            if not self.allowed():
                return self.send_data({"error":"Only the local origin is allowed."},403)
            if self.path not in ("/api/ask","/api/search"):
                return self.send_data({"error":"Not found"},404)
            if self.headers.get("Content-Type","").split(";")[0]!="application/json":
                return self.send_data({"error":"Expected JSON."},415)
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=4096:
                    raise ValueError("Request size invalid")
                data=json.loads(self.rfile.read(size))
                query=data.get("query","")
                limit=int(data.get("limit",6))
                fil=data.get("file") or None
                if not isinstance(query,str) or not query.strip() or len(query)>800:
                    raise ValueError("Enter a question up to 800 characters.")
                if fil and (not isinstance(fil,str) or len(fil)>255):
                    raise ValueError("Invalid filename filter.")
                if not 1<=limit<=10:
                    raise ValueError("Select 1–10 sources")
                hits=Index(db).search(query,limit,fil)
                if self.path=="/api/ask":
                    return self.send_data(answer(query,hits,model,offline_confirmed))
                return self.send_data({"sources":[asdict(h) for h in hits],"engine":"search"})
            except (ValueError,TypeError,AttributeError,KeyError):
                return self.send_data({"error":"Invalid request. Check the question and filters."},400)
            except Exception:
                return self.send_data({"error":"Local index error. Check the terminal and try again."},500)
        def log_message(self,format,*args):
            # Do not record questions or document paths.
            pass
    return Handler

def serve(db,port=8765,model=None,offline_confirmed=False):
    if not 1024<=port<=65535:
        raise ValueError("Use a port from 1024 to 65535")
    if model and not offline_confirmed:
        raise ValueError("Confirm cloud-disabled Ollama or omit --ollama-model")
    server=ThreadingHTTPServer(("127.0.0.1",port),handler_for(db,port,model,offline_confirmed))
    print(f"DocLens running at http://127.0.0.1:{port} — Ctrl+C to stop.",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
