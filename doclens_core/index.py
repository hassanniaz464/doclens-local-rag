"""SQLite FTS5 indexing, BM25 retrieval and deterministic extractive citations."""
from __future__ import annotations
import re
import sqlite3
from pathlib import Path
from contextlib import closing
from dataclasses import dataclass, asdict
from .documents import iter_documents, read_bounded, units_from_bytes, chunk_units, is_safe_path, SUPPORTED

STOP = set("a an and are as at be been being by can could did do does for from had has have how i if in into is it me my of on or our please should so than that the their them then there these they this those to was we were what when where which who why will with would you your about tell give explain find show list according".split())
WORD = re.compile(r"[^\W_]+", re.UNICODE)

def terms(text):
    return [w.casefold() for w in WORD.findall(text) if (len(w)>1 or w.isdigit()) and w.casefold() not in STOP]

def unique_terms(text):
    return list(dict.fromkeys(terms(text)))[:24]

def matching_terms(wanted,content):
    """Exact and modest prefix matching for inflections, not semantic inference."""
    result=set()
    for word in wanted:
        if word in content or any(min(len(word),len(x))>=5 and abs(len(word)-len(x))<=5 and
                                  (word.startswith(x) or x.startswith(word)) for x in content):
            result.add(word)
    return result

@dataclass
class Hit:
    citation: int
    filename: str
    location: str
    text: str
    rank: float
    matched_terms: list[str]

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, root TEXT NOT NULL,
  relative_path TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
  modified INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  location TEXT NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(filename,text,tokenize='porter unicode61');
"""

class Index:
    def __init__(self, db: Path):
        self.db=Path(db).expanduser()
        self.db.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as conn:
            try:
                conn.executescript(SCHEMA)
            except sqlite3.OperationalError as e:
                if "fts5" in str(e).lower():
                    raise RuntimeError("This Python's SQLite lacks FTS5. Use a standard recent Python distribution.") from e
                raise
            conn.commit()

    def connect(self):
        c=sqlite3.connect(str(self.db),timeout=10)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=10000")
        c.execute("PRAGMA secure_delete=ON")
        return c

    @staticmethod
    def delete_doc(conn, doc_id):
        conn.execute("DELETE FROM chunk_fts WHERE rowid IN (SELECT id FROM chunks WHERE doc_id=?)",(doc_id,))
        conn.execute("DELETE FROM documents WHERE id=?",(doc_id,))

    def update(self, path: Path, recursive: bool=True, prune: bool=True):
        raw=Path(path).expanduser().absolute()
        if not raw.exists():
            raise FileNotFoundError(raw)
        if raw.is_symlink() or getattr(raw,"is_junction",lambda:False)():
            raise ValueError("Symlink/junction roots are not indexed")
        single=raw.is_file()
        root=raw.parent if single else raw
        if single and raw.suffix.lower() not in SUPPORTED:
            raise ValueError("Unsupported file type")
        if not is_safe_path(raw,root):
            raise ValueError("Selected path is hidden, sensitive-named or a link; skipped")
        stats={"indexed":0,"unchanged":0,"removed":0,"skipped":[]}
        seen=set()
        with closing(self.connect()) as conn:
            for file in iter_documents(raw,recursive):
                full=str(file.resolve())
                seen.add(full)
                old=conn.execute("SELECT * FROM documents WHERE path=?",(full,)).fetchone()
                try:
                    data,digest=read_bounded(file)
                    if old and old["sha256"]==digest and old["root"]==str(root.resolve()):
                        stats["unchanged"]+=1
                        continue
                    extracted=list(chunk_units(units_from_bytes(file,data)))
                    if not extracted:
                        raise ValueError("No extractable text (scan-only PDFs need OCR)")
                    relative=file.relative_to(root).as_posix()
                    st=file.stat()
                    with conn:
                        if old:
                            self.delete_doc(conn,old["id"])
                        doc_id=conn.execute("INSERT INTO documents(path,root,relative_path,sha256,size,modified) VALUES (?,?,?,?,?,?)",
                            (full,str(root.resolve()),relative,digest,len(data),st.st_mtime_ns)).lastrowid
                        for chunk in extracted:
                            cid=conn.execute("INSERT INTO chunks(doc_id,location,text) VALUES (?,?,?)",(doc_id,chunk.location,chunk.text)).lastrowid
                            conn.execute("INSERT INTO chunk_fts(rowid,filename,text) VALUES (?,?,?)",(cid,relative,chunk.text))
                    stats["indexed"]+=1
                except Exception as exc:
                    # Extractors can throw format-specific errors. Do not keep stale original contents in results.
                    if isinstance(exc,sqlite3.Error):
                        raise
                    stats["skipped"].append({"file":file.name,"reason":str(exc)[:180]})
                    if old:
                        with conn:
                            self.delete_doc(conn,old["id"])
                        stats["removed"]+=1
            # Only remove entries which are absent or unsafe; preserve other scopes and nonrecursive subdirectories.
            if not single and prune:
                rows=conn.execute("SELECT id,path FROM documents WHERE root=?",(str(root.resolve()),)).fetchall()
                with conn:
                    for row in rows:
                        p=Path(row["path"])
                        if row["path"] not in seen and (not p.exists() or not is_safe_path(p,root)):
                            self.delete_doc(conn,row["id"])
                            stats["removed"]+=1
        return stats

    def stats(self):
        with closing(self.connect()) as c:
            return {"documents":c.execute("SELECT count(*) FROM documents").fetchone()[0],
                    "chunks":c.execute("SELECT count(*) FROM chunks").fetchone()[0]}

    def clear(self):
        with closing(self.connect()) as c, c:
            c.execute("DELETE FROM chunk_fts")
            c.execute("DELETE FROM documents")

    def search(self, query: str, limit=6, document_filter=None):
        if not isinstance(query,str) or len(query)>800:
            raise ValueError("Question must be at most 800 characters")
        words=unique_terms(query)
        if not words:
            return []
        # Only quoted word tokens go into MATCH; the database receives query values as parameters.
        expression=" OR ".join('"'+w.replace('"','""')+'"' for w in words)
        where=" WHERE chunk_fts MATCH ?"
        params=[expression]
        if document_filter:
            where+=" AND instr(lower(d.relative_path),lower(?))>0"
            params.append(document_filter)
        with closing(self.connect()) as c:
            rows=c.execute("""SELECT d.relative_path,d.root,c.location,c.text,bm25(chunk_fts,0.8,1.0) AS score
                  FROM chunk_fts JOIN chunks c ON c.id=chunk_fts.rowid
                  JOIN documents d ON d.id=c.doc_id"""+where+" ORDER BY score LIMIT ?",params+[min(max(int(limit)*6,12),120)]).fetchall()
        wanted=set(words)
        ranked=[]
        for row in rows:
            content=set(terms(row["text"]+" "+row["relative_path"]))
            matched=sorted(matching_terms(wanted,content))
            # Penalize incidental matches; rank coverage then BM25.
            ranked.append((len(matched)/len(wanted),float(row["score"]),row,matched))
        ranked.sort(key=lambda x:(-x[0],x[1]))
        output=[]
        seen_text=set()
        for coverage,score,row,matched in ranked:
            key=(row["relative_path"],row["text"])
            if key in seen_text:
                continue
            seen_text.add(key)
            root_label=Path(row["root"]).name
            output.append(Hit(len(output)+1, f"{root_label}/{row['relative_path']}",row["location"],row["text"],round(score,6),matched))
            if len(output)>=max(1,min(int(limit),10)):
                break
        return output

def answer_extractive(query, hits):
    """Return verbatim evidence snippets, not model-generated claims."""
    if not hits:
        return {"answer":"I couldn't find relevant evidence in the indexed documents. Try another phrase or index more documents.","sources":[],"engine":"extractive","grounded":False}
    q=set(unique_terms(query))
    choices=[]
    # Terms that appear in many passages have less discriminating value.
    weights={word:1/(1+sum(word in matching_terms({word},set(terms(h.text))) for h in hits)) for word in q}
    for hit in hits:
        section_terms=set()
        for line in hit.text.splitlines():
            if line.lstrip().startswith("#") or (len(line)<65 and len(WORD.findall(line))<=6 and not re.search(r"[.!?;:=0-9]",line)):
                section_terms=matching_terms(q,set(terms(line)))
                continue
            for sentence in re.split(r"(?<=[.!?])\s+",line.strip()):
                if not sentence.strip():
                    continue
                overlap=matching_terms(q,set(terms(sentence)))
                if overlap:
                    relevance=sum(weights[w] for w in overlap)
                    section_bonus=sum(weights[w] for w in section_terms)*0.45
                    # De-emphasize generic disclaimer phrases in the evidence.
                    disclaimer=0.45 if re.search(r"(?i)fictional|synthetic|not an actual",sentence) else 1.0
                    weight=(relevance*2+section_bonus+len(overlap)/max(1,len(set(terms(sentence)))))*disclaimer
                    choices.append((weight,hit.citation,sentence.strip()))
    choices.sort(key=lambda x:(-x[0],x[1]))
    selected=[]
    fingerprints=set()
    for score,cid,sentence in choices:
        if selected and score<choices[0][0]*0.40:
            continue
        fingerprint=re.sub(r"\s+"," ",sentence).casefold()
        if fingerprint in fingerprints:
            continue
        fingerprints.add(fingerprint)
        selected.append(f"“{sentence[:550]}{'…' if len(sentence)>550 else ''}” [{cid}]")
        if len(selected)>=4:
            break
    if not selected:
        return {"answer":"The index returned related passages, but no sufficiently direct quotation. Review the sources or rephrase the question.",
                "sources":[asdict(h) for h in hits],"engine":"extractive","grounded":False}
    return {"answer":"Relevant passages from your documents (quoted, not inferred):\n\n"+"\n\n".join(selected),
            "sources":[asdict(h) for h in hits],"engine":"extractive","grounded":True}
