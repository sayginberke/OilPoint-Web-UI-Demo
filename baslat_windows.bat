@echo off
cd /d "%~dp0"
echo Paketler kuruluyor (internet gerekmez)...
python -m pip install --quiet --no-index --find-links paketler -r requirements.txt
if errorlevel 1 (
  echo Klasordeki paketler bu Python surumune uymadi, internetten deneniyor...
  python -m pip install -r requirements.txt
)
start "" http://localhost:5000
python app.py
pause
