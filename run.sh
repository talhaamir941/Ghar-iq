#!/usr/bin/env bash
[ -d venv ] || python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
python check_setup.py && python app.py
