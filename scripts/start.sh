#!/bin/sh
# Uruchamia API Workspace (port 8502, frontend React) w tle oraz Kalkulator (Streamlit, port 8501) na pierwszym planie.
uvicorn api.app:app --host 0.0.0.0 --port 8502 --log-level warning &
exec streamlit run app.py --server.port=8501 --server.address=0.0.0.0 --server.headless=true
