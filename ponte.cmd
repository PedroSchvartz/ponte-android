@echo off
rem Atalho: "ponte <comando>" no lugar de ".venv\Scripts\python.exe cli.py <comando>".
rem Usa sempre o venv e o cli.py DESTA pasta (%~dp0), rode de onde rodar.
rem As capturas caem em prints\ relativo ao diretorio atual.
"%~dp0.venv\Scripts\python.exe" "%~dp0cli.py" %*
