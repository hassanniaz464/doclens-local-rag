@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.9+ or run the README commands using py.
  pause
  exit /b 1
)
python doclens.py --db .doclens/demo.sqlite3 index demo_docs
if errorlevel 1 (
  echo Indexing failed. Check the output above.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8765 in your browser.
echo Press Ctrl+C to stop the server.
python doclens.py --db .doclens/demo.sqlite3 serve
pause
