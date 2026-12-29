$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python -m pip install -r requirements.txt 'pyinstaller>=6.16,<7'
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
python -c "from pathlib import Path; from presence.ui import icon_image; Path('assets').mkdir(exist_ok=True); icon_image(256).save('assets/presence.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed.' }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name 'Emulator Presence' --icon assets/presence.ico --add-data 'assets/presence.ico;assets' --collect-all customtkinter app.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
Write-Host 'Ready: dist\Emulator Presence.exe'
