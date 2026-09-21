# Forex Bot V1 - Windows VPS setup helper
# Run this inside the Windows VPS using PowerShell as Administrator.

$ErrorActionPreference = "Stop"

Write-Host "Forex Bot V1 Windows VPS setup" -ForegroundColor Cyan
Write-Host "This installs Chrome, MetaTrader 5, Python, Git, and VS Code using winget." -ForegroundColor Cyan

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Host "winget was not found on this VPS." -ForegroundColor Yellow
    Write-Host "Install App Installer from Microsoft Store, or install these apps manually:"
    Write-Host "Google Chrome: https://www.google.com/chrome/"
    Write-Host "MetaTrader 5: https://www.metatrader5.com/en/download"
    Write-Host "Python: https://www.python.org/downloads/windows/"
    Write-Host "Git: https://git-scm.com/download/win"
    Write-Host "VS Code: https://code.visualstudio.com/download"
    exit 1
}

winget source update

winget install --id Google.Chrome --exact --silent --accept-source-agreements --accept-package-agreements
winget install --id MetaQuotes.MetaTrader5 --exact --silent --accept-source-agreements --accept-package-agreements
winget install --id Python.Python.3.12 --exact --silent --accept-source-agreements --accept-package-agreements
winget install --id Git.Git --exact --silent --accept-source-agreements --accept-package-agreements
winget install --id Microsoft.VisualStudioCode --exact --silent --accept-source-agreements --accept-package-agreements

Write-Host ""
Write-Host "Install complete. Restart PowerShell before running python/git commands." -ForegroundColor Green
Write-Host "Next steps:"
Write-Host "1. Open MetaTrader 5 and log in to your DEMO account."
Write-Host "2. Copy your bot folder to the VPS."
Write-Host "3. In the bot folder, run:"
Write-Host "   python -m venv venv"
Write-Host "   .\venv\Scripts\Activate.ps1"
Write-Host "   python -m pip install --upgrade pip"
Write-Host "   python -m pip install -r requirements.txt"
Write-Host "   python main.py"
