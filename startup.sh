#!/bin/bash
# Azure App Service runs this to start the app. It provides $PORT.
python -m streamlit run app.py --server.port "${PORT:-8000}" --server.address 0.0.0.0
