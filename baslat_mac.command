#!/bin/bash
cd "$(dirname "$0")"
echo "Paketler kuruluyor (internet gerekmez)..."
python3 -m pip install --quiet --no-index --find-links paketler -r requirements.txt || python3 -m pip install -r requirements.txt
(sleep 2 && open http://localhost:5000) &
python3 app.py
