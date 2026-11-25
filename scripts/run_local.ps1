# Starts all 5 services locally (no Docker), each in its own PowerShell window.
# Prereqs: python -m venv .venv ; .\.venv\Scripts\pip install -r requirements-dev.txt
#          Ollama running with the model pulled (ollama pull llama3.2:3b)
# Usage:   .\scripts\run_local.ps1

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

$services = @(
    @{ Name = "news-service";       Port = 8102 },
    @{ Name = "summarizer-service"; Port = 8103 },
    @{ Name = "sentiment-service";  Port = 8104 },
    @{ Name = "agent-service";      Port = 8101 },
    @{ Name = "gateway";            Port = 8100 }
)

foreach ($s in $services) {
    $dir = Join-Path $root "services\$($s.Name)"
    $cmd = "`$host.UI.RawUI.WindowTitle = '$($s.Name) :$($s.Port)'; & '$python' -m uvicorn app.main:app --reload --port $($s.Port) --app-dir '$dir'"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $cmd
    Write-Host "Started $($s.Name) on http://localhost:$($s.Port)/docs"
}
