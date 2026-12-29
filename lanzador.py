# -*- coding: utf-8 -*-
"""
lanzador.py — Arranca MARDAMAX EDITOR M3U como aplicación de escritorio.

  · Inicia el servidor de Streamlit en un puerto libre (sin consola)
  · Abre la app en una ventana propia de Edge/Chrome (modo aplicación, sin barra)
  · Al cerrar la ventana, se cierra también el servidor

Los .py del editor se buscan primero junto al .exe, así se pueden modificar
sin volver a generar el ejecutable.
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

APP = "MARDAMAX EDITOR M3U"
SCRIPT = "editor_m3u.py"


def carpeta_app() -> Path:
    """Carpeta del .exe (o de este archivo si se ejecuta con Python)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def carpeta_interna() -> Path:
    return Path(getattr(sys, "_MEIPASS", carpeta_app()))


def localizar_script() -> Path:
    for base in (carpeta_app(), carpeta_interna()):
        if (base / SCRIPT).exists():
            return base / SCRIPT
    raise FileNotFoundError(f"No encuentro {SCRIPT} junto al programa")


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def esperar_servidor(puerto: int, maximo: float = 60) -> bool:
    fin = time.time() + maximo
    while time.time() < fin:
        try:
            with socket.create_connection(("127.0.0.1", puerto), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def buscar_navegador_app() -> str | None:
    """Edge o Chrome, que permiten abrir una URL como ventana de aplicación (--app)."""
    candidatos = [shutil.which("msedge"), shutil.which("chrome")]
    for raiz in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if raiz:
            candidatos += [os.path.join(raiz, r"Microsoft\Edge\Application\msedge.exe"),
                           os.path.join(raiz, r"Google\Chrome\Application\chrome.exe")]
    return next((c for c in candidatos if c and os.path.exists(c)), None)


def abrir_ventana(puerto: int) -> None:
    url = f"http://localhost:{puerto}"
    if not esperar_servidor(puerto):
        print("El servidor no arrancó a tiempo", flush=True)
        os._exit(1)
    if os.environ.get("MARDAMAX_SIN_NAVEGADOR"):   # para pruebas
        return
    nav = buscar_navegador_app()
    if nav:
        perfil = carpeta_app() / "perfil_ventana"
        proc = subprocess.Popen([nav, f"--app={url}", f"--user-data-dir={perfil}",
                                 "--window-size=1500,950", "--no-first-run",
                                 "--no-default-browser-check"])
        proc.wait()        # al cerrar la ventana…
        os._exit(0)        # …se cierra el servidor
    else:
        webbrowser.open(url)   # sin Edge/Chrome: navegador normal (cerrar desde el Administrador de tareas)


def main() -> None:
    base = carpeta_app()
    os.chdir(base)
    # Sin consola (.exe con --windowed) no hay stdout: lo mandamos a un archivo de registro
    if sys.stdout is None or getattr(sys, "frozen", False):
        log = open(base / "mardamax_registro.txt", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    try:
        script = localizar_script()
        sys.path.insert(0, str(script.parent))
        puerto = int(os.environ.get("MARDAMAX_PUERTO") or puerto_libre())
        threading.Thread(target=abrir_ventana, args=(puerto,), daemon=True).start()

        from streamlit.web import cli as stcli
        sys.argv = [
            "streamlit", "run", str(script),
            "--global.developmentMode=false",
            "--server.headless=true",
            f"--server.port={puerto}",
            "--server.address=127.0.0.1",
            "--browser.gatherUsageStats=false",
            "--client.toolbarMode=minimal",
            "--theme.primaryColor=#7B2FF7",
        ]
        print(f"{APP}: {script} en el puerto {puerto}", flush=True)
        stcli.main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise


def _dependencias():  # pragma: no cover
    """No se llama nunca: le dice a PyInstaller qué librerías usa el editor."""
    import pandas, requests  # noqa: F401
    import streamlit.web.cli  # noqa: F401
    import m3u_tester, epg_tools, conexiones  # noqa: F401
    import csv, json, gzip, xml.etree.ElementTree, difflib, unicodedata, ctypes  # noqa: F401


if __name__ == "__main__":
    main()
