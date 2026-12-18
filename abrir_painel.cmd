@echo off
rem Abre o painel do Buscador de Vagas no navegador (so neste PC).
rem Para fechar o painel, feche esta janela.
cd /d "%~dp0"
title Buscador de Vagas - painel
".venv\Scripts\python.exe" -m streamlit run painel\app.py
