@echo off
chcp 65001 >nul
title Crear MARDAMAX EDITOR M3U.exe
cd /d "%~dp0"
echo === 1/3 Instalando lo necesario ===
python -m pip install --upgrade pyinstaller streamlit pandas requests || goto error
echo.
echo === 2/3 Generando el ejecutable (tarda unos minutos) ===
python generar_donacion.py || goto error
python -m PyInstaller --noconfirm --clean "MARDAMAX_EDITOR_M3U.spec"
set "RES=%ERRORLEVEL%"
if exist donacion_cfg.py del /q donacion_cfg.py
if not "%RES%"=="0" goto error
echo.
echo === 3/3 Copiando los archivos editables junto al .exe ===
set DEST=dist\MARDAMAX EDITOR M3U
copy /y editor_m3u.py "%DEST%\" >nul
copy /y m3u_tester.py "%DEST%\" >nul
copy /y epg_tools.py "%DEST%\" >nul
copy /y conexiones.py "%DEST%\" >nul
copy /y logo_mardamax.png "%DEST%\" >nul
if exist conexiones_guardadas.json copy /y conexiones_guardadas.json "%DEST%\" >nul
echo.
echo ===========================================================
echo  LISTO:  %DEST%\MARDAMAX EDITOR M3U.exe
echo  Puedes copiar esa carpeta entera donde quieras.
echo ===========================================================
if /i "%~1"=="silencioso" exit /b 0
explorer "%DEST%"
pause
exit /b 0
:error
echo.
echo *** Ha fallado. Copia el texto de arriba y pásaselo a Claude. ***
pause
exit /b 1
