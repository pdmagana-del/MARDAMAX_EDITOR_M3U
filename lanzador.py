# -*- coding: utf-8 -*-
"""
lanzador.py — Arranca MARDAMAX EDITOR M3U como aplicación de escritorio.

  · Abre enseguida una ventana propia de Edge/Chrome (modo aplicación, sin barra)
    con una pantalla de «Cargando…»
  · Mientras tanto inicia el servidor de Streamlit en un puerto libre (sin consola);
    cuando está listo, la ventana pasa sola al editor
  · Al cerrar la ventana, se cierra también el servidor

Los .py del editor se buscan primero junto al .exe, así se pueden modificar
sin volver a generar el ejecutable.

En mardamax_registro.txt queda anotado cuántos segundos tarda cada paso.
"""
import faulthandler
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP = "MARDAMAX EDITOR M3U"
SCRIPT = "editor_m3u.py"
INICIO = time.time()
CARGADO = threading.Event()   # Streamlit ya importado
VISTA = threading.Event()     # la ventana ya muestra la pantalla de carga

# Pantalla de espera: pregunta al servidor si ya está listo y entonces abre el editor
CARGANDO = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<title>MARDAMAX EDITOR M3U</title><style>
body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;
justify-content:center;font-family:'Segoe UI',sans-serif;background:#fff;color:#444}
h1{font-size:1.8rem;margin:0 0 1.4rem;color:#5B1FD6}
.r{width:42px;height:42px;border:5px solid #e6dcfb;border-top-color:#7B2FF7;
border-radius:50%;animation:g 1s linear infinite}@keyframes g{to{transform:rotate(360deg)}}
@media(prefers-color-scheme:dark){body{background:#0e1117;color:#ccc}h1{color:#B98AFF}}
</style></head><body><h1>MARDAMAX EDITOR M3U</h1><div class="r"></div><p id="m">Cargando…</p>
<script>
let fallos=0;
async function mirar(){
  try{const r=await fetch('/_stcore/health',{cache:'no-store'});
      fallos=0;
      if(r.ok){location.replace('/');return}}
  catch(e){if(++fallos>60){document.querySelector('.r').remove();
      document.getElementById('m').textContent=
      'El programa no ha podido arrancar. Mira el archivo mardamax_registro.txt';return}}
  setTimeout(mirar,250)}
mirar()
</script></body></html>""".encode("utf-8")


def anotar(texto: str) -> None:
    print(f"[{time.time() - INICIO:5.1f} s] {texto}", flush=True)


class _Espera(BaseHTTPRequestHandler):
    timeout = 2

    def do_GET(self):
        es_pagina = self.path == "/"
        cuerpo = CARGANDO if es_pagina else b""
        self.send_response(200 if es_pagina else 503)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)
        if es_pagina:
            VISTA.set()
            anotar("Ventana visible (pantalla de carga)")

    def log_message(self, *args):
        pass


class _ServidorEspera(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = os.name != "nt"   # en Windows permitiría puertos duplicados

    def __init__(self, *args):
        self.abiertas = set()
        super().__init__(*args)

    def process_request(self, request, client_address):
        self.abiertas.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        self.abiertas.discard(request)
        super().shutdown_request(request)

    def handle_error(self, request, client_address):
        pass

    def cerrar(self):
        self.shutdown()
        self.server_close()
        for conexion in list(self.abiertas):   # el navegador deja conexiones de reserva
            self.shutdown_request(conexion)


def iniciar_espera(puerto: int) -> _ServidorEspera | None:
    """Pantalla de carga en el mismo puerto que usará después Streamlit."""
    try:
        srv = _ServidorEspera(("127.0.0.1", puerto), _Espera)
    except OSError:
        return None
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                     daemon=True).start()
    return srv


def cerrar_espera(srv: _ServidorEspera | None, puerto: int) -> None:
    """Deja libre el puerto para Streamlit."""
    if srv is None:
        return
    srv.cerrar()
    for _ in range(50):
        with socket.socket() as s:
            if os.name != "nt":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", puerto))
                return
            except OSError:
                time.sleep(0.1)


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


def _precargar() -> None:
    """Adelanta las librerías del editor mientras el navegador abre la página."""
    try:
        import pandas, requests  # noqa: F401
    except Exception:  # noqa: BLE001
        pass


def relevar_al_abrir_puerto(srv: _ServidorEspera | None, puerto: int) -> None:
    """Mantiene la pantalla de carga hasta el instante en que Streamlit va a ocupar el
    puerto, para que el navegador no lo encuentre nunca vacío («rechazó la conexión»)."""
    if srv is None:
        return
    original = socket.socket.bind

    def bind(sock, direccion):
        if direccion == ("127.0.0.1", puerto):
            socket.socket.bind = original
            threading.Thread(target=_precargar, daemon=True).start()
            if not os.environ.get("MARDAMAX_SIN_NAVEGADOR"):
                VISTA.wait(30)       # una vez visible, la página reintenta sola
            cerrar_espera(srv, puerto)
            anotar("Servidor del editor en marcha")
        return original(sock, direccion)

    socket.socket.bind = bind


def perfil_en_uso(perfil: Path) -> bool:
    """En Windows, Edge/Chrome mantiene bloqueado «lockfile» mientras la ventana está abierta."""
    try:
        (perfil / "lockfile").unlink(missing_ok=True)
        return False
    except OSError:
        return True


def ventanas_conectadas() -> int:
    """Páginas del editor conectadas ahora mismo al servidor."""
    if not CARGADO.is_set():     # importarlo a la vez desde dos hilos bloquearía el arranque
        return 0
    try:
        from streamlit.runtime import Runtime
        return Runtime.instance()._session_mgr.num_active_sessions() if Runtime.exists() else 0
    except Exception:  # noqa: BLE001
        return 0


def esperar_cierre(proc: subprocess.Popen, perfil: Path) -> None:
    """Vuelve cuando se ha cerrado la ventana. No basta con esperar a `proc`: a veces Edge
    pasa la ventana a otro proceso y el primero termina enseguida."""
    vista, terminado, ultima = False, False, time.time()
    while True:
        if not terminado and proc.poll() is not None:
            terminado = True
            anotar(f"El proceso inicial del navegador ha terminado (código {proc.returncode})")
        if ventanas_conectadas() or perfil_en_uso(perfil):
            vista, ultima = True, time.time()
        # Sin rastro de la ventana: margen corto si ya se había visto, largo si aún está abriendo
        elif terminado and time.time() - ultima > (4 if vista else 120):
            return
        time.sleep(0.5)


def carpeta_perfil() -> Path:
    """Perfil de la ventana, en la carpeta de datos del usuario: así se conserva al
    regenerar el .exe (crear un perfil nuevo es lo que más tarda en Edge)."""
    raiz = os.environ.get("LOCALAPPDATA")
    base = Path(raiz) / "MardamaxEditorM3U" if raiz else carpeta_app()
    for n in ("", "_2", "_3", "_4"):
        perfil = base / f"perfil_ventana{n}"
        try:
            perfil.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        if not perfil_en_uso(perfil):   # si no, lo está usando otra ventana del programa
            return perfil
    return carpeta_app() / "perfil_ventana"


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
    if os.environ.get("MARDAMAX_SIN_NAVEGADOR"):   # para pruebas
        return
    url = f"http://127.0.0.1:{puerto}/"
    nav = buscar_navegador_app()
    if nav:
        perfil = carpeta_perfil()
        proc = subprocess.Popen([nav, f"--app={url}", f"--user-data-dir={perfil}",
                                 "--window-size=1500,950", "--no-first-run",
                                 "--no-default-browser-check",
                                 # Solo es la ventana del editor: sin extensiones,
                                 # sincronización ni descargas de componentes de Edge
                                 "--disable-extensions", "--disable-sync",
                                 "--disable-component-update",
                                 "--disable-background-networking",
                                 "--disable-background-mode", "--disable-default-apps"])
        anotar("Abriendo la ventana")
        esperar_cierre(proc, perfil)   # al cerrar la ventana…
        anotar("Ventana cerrada")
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
        faulthandler.enable(log)       # anota también los cierres bruscos
    try:
        script = localizar_script()
        sys.path.insert(0, str(script.parent))
        puerto = int(os.environ.get("MARDAMAX_PUERTO") or puerto_libre())
        espera = iniciar_espera(puerto)
        threading.Thread(target=abrir_ventana, args=(puerto,), daemon=True).start()

        from streamlit.web import bootstrap, cli as stcli  # noqa: F401  (lo que más tarda)
        CARGADO.set()
        anotar("Streamlit cargado")
        sys.argv = [
            "streamlit", "run", str(script),
            "--global.developmentMode=false",
            "--server.headless=true",
            f"--server.port={puerto}",
            "--server.address=127.0.0.1",
            "--server.fileWatcherType=none",      # no vigilar cambios en los .py
            "--browser.gatherUsageStats=false",
            "--client.toolbarMode=minimal",
            "--theme.primaryColor=#7B2FF7",
        ]
        relevar_al_abrir_puerto(espera, puerto)
        anotar(f"{APP}: {script} en el puerto {puerto}")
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
