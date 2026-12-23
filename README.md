# DocLens — Local Document Search & Cited RAG

A privacy-first, lightweight Python tool for searching local documents and answering questions with traceable citations. Designed for ordinary laptops: the default engine uses SQLite full-text search rather than a large language model. An optional, explicitly enabled **local Ollama** backend provides generative RAG over the same evidence.

**No mandatory third-party packages, API keys, GPU, cloud services or subscription.**

## Features

- Local incremental indexing with SHA-256 change detection and source-preserving chunks.
- SQLite FTS5 + BM25 full-text retrieval, filename filtering, and relevant excerpts.
- Cited answers pointing to exact filenames, line ranges, DOCX paragraphs or PDF pages.
- Offline extractive mode by default; quotations distinguish evidence from inference.
- Optional local generative RAG with Ollama, citation-ID validation and safe extractive fallback.
- Terminal interface and responsive localhost dashboard, with zero external scripts/analytics.
- TXT, Markdown, CSV, JSON, RST, LOG and DOCX support; optional PDF text extraction.
- No recursive symlink traversal, hidden-file scanning, or sensitive-name indexing.
- Automated tests and cross-platform CI.

## Quick start (Windows Command Prompt)

Install Python **3.9 or newer** if needed. Extract the repository. In CMD, navigate to the extracted directory (the folder containing `doclens.py`):

```bat
python --version
python -m unittest discover -s tests -v
python doclens.py --db .doclens/demo.sqlite3 index demo_docs
python doclens.py --db .doclens/demo.sqlite3 ask "What is the application deadline?"
python doclens.py --db .doclens/demo.sqlite3 serve
```

Open **http://127.0.0.1:8765** in a browser. The included sample documents are fictional and explicitly labeled. The first sample answer cites March 15, 2027 from the fictional admissions file; it is not real-world admissions advice.

If your Windows setup uses `py`, replace `python` with `py`. Alternatively, double-click `run_demo.cmd` to run the demo with installed Python.

### Use your own documents

Create a dedicated folder containing **only the documents you intentionally want to index**. Do not point DocLens at your entire home directory, downloads folder, or files containing identity documents, passwords, financial records or other sensitive information.

```bat
python doclens.py index "C:\path\to\my-selected-documents"
python doclens.py stats
python doclens.py search "application deadline"
python doclens.py ask "What does the document say about the refund policy?"
python doclens.py serve
```

Run `index` again after adding or editing documents. Changed files are re-indexed; deleted or newly excluded files are removed from that folder's index. These changes never modify the source documents. The default database is `%LOCALAPPDATA%\.doclens\index.sqlite3` on Windows and `~/.doclens/index.sqlite3` on macOS/Linux.

Use separate indexes for independent projects:

```bat
python doclens.py --db .doclens/project.sqlite3 index "C:\path\to\project-documents"
python doclens.py --db .doclens/project.sqlite3 serve
```

### Optional PDF support

Most text-readable PDFs are supported with pypdf:

```bat
python -m pip install "pypdf>=5,<8"
python doclens.py index "C:\path\to\my-selected-documents"
```

PDF references cite page numbers. Scanned/image-only PDFs require OCR, which is not included. Encrypted, very large (>20 MiB) and >250-page PDFs are skipped. A carefully selected, trustworthy PDF is recommended: PDF extraction can be memory-heavy for complex file contents. DOCX support uses the standard-library ZIP/XML parser; it cites extracted paragraph numbers and does not run macros.

## How it works

```text
User-selected documents
   │
   ├─ Extract text with original locations
   ├─ Skip hidden/sensitive-name paths and links
   └─ Chunk with bounded size and overlap
          │
          ▼
   SQLite documents + chunks + FTS5 index
          │
   Lexical search / BM25 + query-term coverage
          │
          ▼
   Ranked evidence [1], [2], [3]...
          │
          ├─ Default: deterministic extractive quotations
          └─ Optional: local LLM synthesis + citation ID validation
          │
          ▼
   CLI or localhost dashboard · filename + position + passage
```

Unlike a chatbot relying on its training data, DocLens explicitly retrieves evidence from your selected documents. The default mode is **retrieval and extractive question answering, not an LLM**. Generative RAG is available with the optional model backend below. Lexical ranking can miss paraphrases or synonyms; it is not vector/semantic search. A matching passage is not necessarily a complete or correct answer, and no-hit queries abstain rather than invent evidence.

## Optional generative RAG using a local model

This is not required. Local generative models can use significant RAM, CPU/GPU and disk space, especially on older computers. The default extractive engine is considerably lighter and requires no inference runtime.

1. Install Ollama separately if your hardware is suitable.
2. **Disable Ollama cloud features** in its server configuration (see [Ollama local-only documentation](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)), restart the Ollama server, and verify that its log indicates the cloud is disabled. Choose an installed local model from `ollama list`; do not use cloud models.
3. Run the following, replacing `YOUR_INSTALLED_MODEL` with its actual tag.

```bat
python doclens.py ask "Summarise the project requirements" --ollama-model YOUR_INSTALLED_MODEL --confirm-offline-ollama
python doclens.py serve --ollama-model YOUR_INSTALLED_MODEL --confirm-offline-ollama
```

DocLens contacts only the local Ollama interface at 127.0.0.1:11434, ignores proxies, refuses redirects, requires explicit confirmation and rejects cloud-looking or uninstalled models. The confirmation is your responsibility; it does not inspect the server's separate cloud configuration. Do not use a remote/proxy Ollama server. The app sends the question and retrieved passages to that **local** running model and checks that it only refers to valid citation IDs. Citation validation prevents nonexistent references; it cannot prove every generated claim is supported. If generation fails, times out or has invalid citations, DocLens returns extractive evidence.

No models are automatically downloaded, no cloud inference is configured, and there are no paid API calls.

## All commands

| Command | Purpose |
|---|---|
| `index PATH` | Index a selected file/folder; re-index changed files |
| `index PATH --no-recursive` | Only files directly in the directory |
| `index PATH --no-prune` | Keep old index entries even if files are removed |
| `search "keywords"` | Ranked passages with citations |
| `ask "question"` | Extractive cited answer |
| `ask "question" --file admissions` | Restrict retrieval to matching filenames |
| `ask "question" --json` | Machine-readable answer and source evidence |
| `stats` | Indexed document and passage counts |
| `serve --port 8766` | Read-only localhost UI |
| `clear --yes` | Clear indexed text and metadata, not source files |
| `--db PATH` before command | Select a different local index |

## Privacy and safety

- There is no cloud API, telemetry, external web request or auto-discovery of personal folders in the default setup.
- The app stores extracted document text and file paths **in plaintext in SQLite**. It is not an encrypted vault. Never store credentials, passport/EID details, bank statements or private keys there. Filename-based exclusions are a safety net, not a complete classifier.
- The dashboard binds to loopback and rejects cross-origin requests. Do not expose it through a tunnel, public hosting, port forwarding, or a shared network without a proper authentication/security design.
- Only explicitly selected local paths are indexed. Search and question answering use the database, not arbitrary filesystem access.
- Documents are treated as untrusted evidence; there is no shell, browser, email, device-control or automatic action tool.
- The browser UI serves no third-party assets and displays source text as plain text rather than rendering document HTML.
- The database is an owned local file. Clear the index or delete the database yourself when no longer needed; do not rely on logical clearing for guaranteed forensic erasure. Keep local backups, private inputs and SQLite files out of GitHub.

## Tests and development

```bat
python -m unittest discover -s tests -v
```

The suite covers retrieval, citation locations, no-evidence abstention, incremental updates/deletion, private-name and symlink exclusion, safe query construction, long-line chunking, DOCX extraction, database clearing, Ollama guards and citation validation (mocked), and the actual local HTTP endpoint including cross-origin rejection.

```text
doclens-local-rag/
├── doclens.py                  # CLI entry point
├── doclens_core/
│   ├── documents.py            # extraction and provenance-aware chunking
│   ├── index.py                # SQLite FTS5, lexical rank and extractive answers
│   ├── generate.py             # optional local Ollama integration
│   └── web.py                  # loopback-only HTTP UI
├── demo_docs/                  # intentionally fictional example data
├── tests/test_doclens.py       # automated test suite
├── .github/workflows/tests.yml # Windows/Linux test matrix
├── run_demo.cmd                # optional Windows launcher
├── pyproject.toml
├── .gitignore
└── README.md
```

## Future improvements

- Optional local embeddings and hybrid semantic + lexical retrieval.
- Better chunk ranking with query expansion and evaluation using labeled questions.
- Citation navigation by precise character span.
- Improved PDF handling / optional OCR.
- Multiple indexed collections and explicit import management in the UI.

This project was developed with AI-assisted coding and validated against deterministic tests and synthetic examples. No external model output was claimed without evidence.

## Technical references

- [SQLite FTS5](https://sqlite.org/fts5.html)
- [Ollama local generate API](https://docs.ollama.com/api/generate)
- [Ollama cloud-off configuration](https://docs.ollama.com/faq)
- [pypdf text extraction](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)
