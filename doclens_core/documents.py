"""Bounded local document extraction and source-preserving chunking."""
from __future__ import annotations
import hashlib
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000
MAX_PAGES = 250
SUPPORTED = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".rst", ".docx", ".pdf"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".doclens", ".hassan_agent"}
SENSITIVE = re.compile(r"(?i)(?:^|[ ._\-])(passport|emirates[ _\-]?id|eid|credentials?|passwords?|secrets?|private[ _\-]?key|bank[ _\-]?statement)(?:$|[ ._\-])")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

@dataclass(frozen=True)
class Chunk:
    text: str
    location: str

def blocked_name(p: Path) -> bool:
    return p.name.startswith(".") or p.name.lower() in SKIP_DIRS or bool(SENSITIVE.search(p.name))

def is_safe_path(p: Path, root: Path) -> bool:
    """No symlinks/junctions, hidden paths, sensitive-name paths or outside-root reads."""
    try:
        candidate = p.absolute()
        base = root.absolute()
        relative = candidate.relative_to(base)
        check = base
        if blocked_name(check) or check.is_symlink() or getattr(check,"is_junction",lambda:False)():
            return False
        for part in relative.parts:
            check /= part
            if blocked_name(check) or check.is_symlink() or getattr(check,"is_junction",lambda:False)():
                return False
        candidate.resolve().relative_to(base.resolve())
        return True
    except (ValueError, OSError):
        return False

def iter_documents(root: Path, recursive: bool = True):
    # Path.walk is only available in recent Python; use os.walk for Python 3.9+.
    import os
    if root.is_file():
        if root.suffix.lower() in SUPPORTED and is_safe_path(root,root.parent):
            yield root
        return
    for folder, dirs, files in os.walk(root, followlinks=False):
        base = Path(folder)
        dirs[:] = sorted(d for d in dirs if recursive and is_safe_path(base/d,root))
        for name in sorted(files):
            p = base/name
            if p.suffix.lower() in SUPPORTED and is_safe_path(p,root):
                yield p

def read_bounded(path: Path):
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ValueError("File exceeds the 20 MiB indexing limit")
    with path.open("rb") as f:
        data = f.read(MAX_FILE_BYTES+1)
    if len(data)>MAX_FILE_BYTES:
        raise ValueError("File grew beyond the indexing limit")
    return data, hashlib.sha256(data).hexdigest()

def units_from_bytes(path: Path, data: bytes):
    """Yield (unit text, optional fixed location). Text uses original line numbers."""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            entry = z.getinfo("word/document.xml")
            if entry.file_size > MAX_TEXT_CHARS*4:
                raise ValueError("DOCX content exceeds the extraction limit")
            with z.open(entry) as f:
                xml = f.read(MAX_TEXT_CHARS*4+1)
            if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                raise ValueError("Unsupported XML declarations")
            root = ET.fromstring(xml)
            paragraphs = ["".join((t.text or "") for t in p.iter(W+"t")) for p in root.iter(W+"p")]
            for i,p in enumerate(paragraphs,1):
                if p.strip():
                    yield p, "paragraph "+str(i)
        return
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ValueError("PDF support is optional: install pypdf, then re-index") from None
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF skipped; no password handling")
        if len(reader.pages)>MAX_PAGES:
            raise ValueError("PDF exceeds the 250-page limit")
        for i,page in enumerate(reader.pages,1):
            text = page.extract_text() or ""
            if text.strip():
                yield text, "page "+str(i)
        return
    if data.startswith((b"\xff\xfe",b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        if b"\x00" in data:
            raise ValueError("Binary-looking text file skipped")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252",errors="replace")
    yield text, None

def chunk_units(units, target_chars=1100, overlap_lines=2):
    """Chunk text without losing provenance. Long lines split at whitespace."""
    total=0
    for text, fixed in units:
        total += len(text)
        if total>MAX_TEXT_CHARS:
            raise ValueError("Extracted text exceeds the indexing limit")
        if not text.strip():
            continue
        pieces=[]
        for i,line in enumerate(text.splitlines(),1):
            line=line.strip()
            if not line:
                continue
            while len(line)>target_chars:
                cut=line.rfind(" ",0,target_chars+1)
                if cut<target_chars//2:
                    cut=target_chars
                pieces.append((i,line[:cut].strip()))
                line=line[cut:].strip()
            if line:
                pieces.append((i,line))
        j=0
        while j<len(pieces):
            end=j
            length=0
            while end<len(pieces) and (end==j or length+len(pieces[end][1])+1<=target_chars):
                length+=len(pieces[end][1])+1
                end+=1
            group=pieces[j:end]
            location=fixed or (f"line {group[0][0]}" if group[0][0]==group[-1][0] else f"lines {group[0][0]}–{group[-1][0]}")
            yield Chunk("\n".join(x[1] for x in group),location)
            if end==len(pieces):
                break
            j=max(j+1,end-overlap_lines)
