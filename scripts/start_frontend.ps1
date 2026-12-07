$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $RepoRoot "frontend"

Write-Host "Starting Meridian Credit frontend server (no-store) at http://localhost:5500 ..." -ForegroundColor Cyan
Write-Host "Open live MySQL-backed workspace: http://localhost:5500/?backend=http://127.0.0.1:8001" -ForegroundColor Green
Set-Location $RepoRoot
python -c "
import functools, http.server, socketserver
class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, must-revalidate')
        super().end_headers()
class ReusableServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
handler = functools.partial(NoCacheHandler, directory=r'$FrontendDir')
with ReusableServer(('127.0.0.1', 5500), handler) as httpd:
    httpd.serve_forever()
"
