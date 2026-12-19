Set-Location $PSScriptRoot
& .venv\Scripts\python -m services.viewer demos --image assets/nuke.png --out viewer.html @args
