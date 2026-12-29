@echo off
chcp 65001 >nul
title Preparar distribución de MARDAMAX EDITOR M3U
cd /d "%~dp0"
set "ORIGEN=dist\MARDAMAX EDITOR M3U"
set "RAIZ=..\DISTRIBUCION"
set "DESTINO=%RAIZ%\MARDAMAX EDITOR M3U"

if not exist "%ORIGEN%\MARDAMAX EDITOR M3U.exe" (
    echo Todavia no existe el .exe: lo genero primero con crear_exe.bat ...
    echo.
    call crear_exe.bat silencioso || goto error
)
if not exist "%ORIGEN%\MARDAMAX EDITOR M3U.exe" goto error

echo === 1/4 Copiando el programa (sin tus datos personales) ===
if exist "%RAIZ%" rmdir /s /q "%RAIZ%"
robocopy "%ORIGEN%" "%DESTINO%" /E /NFL /NDL /NJH /NJS /NP ^
    /XF conexiones_guardadas.json mardamax_registro.txt *.pyc paypal.txt donacion_cfg.py ^
        editor_m3u.py m3u_tester.py epg_tools.py conexiones.py logo_mardamax.png ^
    /XD perfil_ventana listas_exportadas __pycache__ >nul
if errorlevel 8 goto error

echo === 2/4 Poniendo la última versión del editor (dentro de _internal) ===
for %%F in (editor_m3u.py m3u_tester.py epg_tools.py conexiones.py logo_mardamax.png) do (
    if exist "%%F" copy /y "%%F" "%DESTINO%\_internal\" >nul
)
mkdir "%DESTINO%\listas_exportadas" >nul 2>&1

echo === 3/4 Creando LEEME.txt ===
> "%DESTINO%\LEEME.txt" (
    echo MARDAMAX EDITOR M3U
    echo ===================
    echo.
    echo 1. Copia esta carpeta entera donde quieras, por ejemplo en Documentos.
    echo 2. Abre "MARDAMAX EDITOR M3U.exe". No hace falta instalar Python ni nada mas.
    echo 3. Si Windows dice "Windows protegio su PC": Mas informacion - Ejecutar de todas formas.
    echo.
    echo - Se abre en una ventana propia; al cerrarla se cierra el programa.
    echo - Tus conexiones guardadas y las listas exportadas se guardan en esta carpeta.
    echo - Si algo falla, mira el archivo mardamax_registro.txt.
    echo - No borres la subcarpeta _internal: el programa la necesita.
    echo.
    echo Requisitos: Windows 10 u 11 de 64 bits.
)

echo === 4/4 Comprimiendo en MARDAMAX_EDITOR_M3U.zip (tarda un poco) ===
powershell -NoProfile -Command "Compress-Archive -Path '%DESTINO%' -DestinationPath '%RAIZ%\MARDAMAX_EDITOR_M3U.zip' -Force" || goto error

echo.
echo ================================================================
echo  LISTO en PROYECTO_M3U_EDITOR\DISTRIBUCION
echo   - Carpeta "MARDAMAX EDITOR M3U"  (limpia, sin tus conexiones)
echo   - MARDAMAX_EDITOR_M3U.zip        (para enviar o subir)
echo ================================================================
explorer "%RAIZ%"
pause
exit /b 0

:error
echo.
echo *** Ha fallado. Copia el texto de arriba y pásaselo a Claude. ***
pause
exit /b 1
