# -*- mode: python ; coding: utf-8 -*-
# Configuración de PyInstaller para MARDAMAX EDITOR M3U (usa: crear_exe.bat)
import os
from PyInstaller.utils.hooks import collect_all, copy_metadata

datas, binaries, ocultos = [], [], []
d, b, h = collect_all("streamlit")
datas += d; binaries += b; ocultos += h
datas += copy_metadata("streamlit")
# Copia interna de respaldo de los archivos del editor (los de junto al .exe tienen prioridad)
datas += [(f, ".") for f in ("editor_m3u.py", "m3u_tester.py", "epg_tools.py",
                            "conexiones.py", "logo_mardamax.png")]

a = Analysis(
    ["lanzador.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    # donacion_cfg (enlace de PayPal) va compilado dentro del .exe, nunca como archivo suelto
    hiddenimports=ocultos + ["m3u_tester", "epg_tools", "conexiones"]
                  + (["donacion_cfg"] if os.path.exists("donacion_cfg.py") else []),
    # Librerías que Streamlit o pandas aprovechan si están instaladas, pero que el editor no usa
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "scipy", "plotly", "_plotly_utils",
              "sqlalchemy", "clickhouse_connect", "psycopg2", "openpyxl", "lxml",
              "pydeck", "setuptools", "pkg_resources"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MARDAMAX EDITOR M3U",
    console=False,               # sin ventana negra de consola
    icon="logo_mardamax.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, name="MARDAMAX EDITOR M3U")
