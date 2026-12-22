# Starts the 6 Python services locally (no Docker), each in its own PowerShell window.
# Prereqs: python -m venv .venv ; .\.venv\Scripts\pip install -r requirements-dev.txt
#          GEMINI_API_KEY in .env (copy .env.example), or LLM_PROVIDER=ollama and EMBEDDING_PROVIDER=ollama
# Usage:   .\scripts\run_local.ps1

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

# Load .env (KEY=value lines) so the services see the same settings as Docker Compose.
$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$' -and $Matches[2]) {
            Set-Item -Path "Env:$($Matches[1])" -Value $Matches[2]
        }
    }
}
if (-not $env:QDRANT_URL) { $env:QDRANT_URL = ":memory:" }  # no Qdrant server needed locally

$services = @(
    @{ Name = "news-service";       Port = 8102 },
    @{ Name = "summarizer-service"; Port = 8103 },
    @{ Name = "sentiment-service";  Port = 8104 },
    @{ Name = "rag-service";        Port = 8106 },
    @{ Name = "agent-service";      Port = 8101 },
    @{ Name = "gateway";            Port = 8100 }
)

foreach ($s in $services) {
    $dir = Join-Path $root "services\$($s.Name)"
    $cmd = "`$host.UI.RawUI.WindowTitle = '$($s.Name) :$($s.Port)'; & '$python' -m uvicorn app.main:app --reload --port $($s.Port) --app-dir '$dir'"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $cmd
    Write-Host "Started $($s.Name) on http://localhost:$($s.Port)/docs"
}
