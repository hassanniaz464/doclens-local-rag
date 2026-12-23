#!/usr/bin/env python3
"""DocLens: local document search and evidence-based question answering."""
from __future__ import annotations
import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from doclens_core.index import Index
from doclens_core.generate import answer

DEFAULT_DB=Path(os.environ.get("LOCALAPPDATA",str(Path.home()))) / ".doclens" / "index.sqlite3"
def display(obj):
    print(json.dumps(obj,ensure_ascii=False,indent=2))
def show_answer(result):
    print("\n"+result["answer"])
    if result.get("note"):
        print("\nNote: "+result["note"])
    print("\nEngine: "+result["engine"])
    if result["sources"]:
        print("\nSources (retrieved passages):")
        for s in result["sources"]:
            print(f" [{s['citation']}] {s['filename']} · {s['location']}")

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=DEFAULT_DB,help="Local SQLite index, default ~/.doclens or LOCALAPPDATA/.doclens")
    sub=p.add_subparsers(dest="command",required=True)
    ix=sub.add_parser("index",help="Index an explicitly selected file or folder")
    ix.add_argument("path",type=Path)
    ix.add_argument("--no-recursive",action="store_true")
    ix.add_argument("--no-prune",action="store_true")
    for command in ("search","ask"):
        x=sub.add_parser(command)
        x.add_argument("query")
        x.add_argument("--limit",type=int,default=6,choices=range(1,11),metavar="1..10")
        x.add_argument("--file",help="Filter by part of filename")
        x.add_argument("--json",action="store_true")
        if command=="ask":
            x.add_argument("--ollama-model",help="Optional installed local model")
            x.add_argument("--confirm-offline-ollama",action="store_true",help="Confirm Ollama server has cloud disabled")
    sub.add_parser("stats")
    cl=sub.add_parser("clear",help="Clear the local index; source files are unchanged")
    cl.add_argument("--yes",action="store_true")
    srv=sub.add_parser("serve",help="Start localhost browser UI")
    srv.add_argument("--port",type=int,default=8765)
    srv.add_argument("--ollama-model")
    srv.add_argument("--confirm-offline-ollama",action="store_true")
    args=p.parse_args(argv)
    try:
        idx=Index(args.db)
        if args.command=="index":
            stats=idx.update(args.path,not args.no_recursive,not args.no_prune)
            display(stats)
            print("Local index:",idx.stats())
        elif args.command=="stats":
            display(idx.stats())
        elif args.command=="clear":
            if not args.yes:
                p.error("Use clear --yes to remove the index contents (not your documents).")
            idx.clear()
            print("Index cleared. Original documents unchanged.")
        elif args.command in ("search","ask"):
            hits=idx.search(args.query,args.limit,args.file)
            if args.command=="ask":
                result=answer(args.query,hits,args.ollama_model,args.confirm_offline_ollama)
                display(result) if args.json else show_answer(result)
            else:
                if args.json:
                    display([asdict(h) for h in hits])
                elif not hits:
                    print("No matching passages.")
                else:
                    for h in hits:
                        print(f"\n[{h.citation}] {h.filename} · {h.location}\n{h.text}\n")
        elif args.command=="serve":
            from doclens_core.web import serve
            serve(args.db,args.port,args.ollama_model,args.confirm_offline_ollama)
        return 0
    except (OSError,ValueError,RuntimeError) as e:
        print("Error:",e,file=sys.stderr)
        return 1

if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    raise SystemExit(main())
