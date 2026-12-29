#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generar_m3u_xtream.py — Genera un archivo .m3u a partir de servidor, usuario y
contraseña de una cuenta Xtream Codes.

Uso:
  python generar_m3u_xtream.py http://servidor.com:8080 USUARIO CLAVE
  python generar_m3u_xtream.py http://servidor.com:8080 USUARIO CLAVE -o mi_lista.m3u --vod
  python generar_m3u_xtream.py http://servidor.com:8080 USUARIO CLAVE --formato m3u8

Si no pasas la contraseña, te la pide sin mostrarla en pantalla.
"""
import argparse
import getpass
import sys

from m3u_tester import UA_DEFECTO, UAS_PRESET, descargar_xtream, parsear_m3u


def main():
    ap = argparse.ArgumentParser(description="Genera una lista M3U desde una cuenta Xtream.")
    ap.add_argument("servidor", help="p. ej. http://servidor.com:8080")
    ap.add_argument("usuario")
    ap.add_argument("clave", nargs="?", help="Si se omite, se pide por teclado")
    ap.add_argument("-o", "--salida", default="lista_xtream.m3u")
    ap.add_argument("--vod", action="store_true", help="Incluir también películas")
    ap.add_argument("--formato", choices=["ts", "m3u8"], default="ts")
    ap.add_argument("--app", choices=list(UAS_PRESET), default=None,
                    help="App con la que identificarse (por defecto TiviMate)")
    a = ap.parse_args()

    clave = a.clave or getpass.getpass("Contraseña: ")
    ua = UAS_PRESET[a.app] if a.app else UA_DEFECTO
    print("Pidiendo la lista al servidor…")
    try:
        texto = descargar_xtream(a.servidor, a.usuario, clave, ua,
                                 incluir_vod=a.vod, formato=a.formato)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Error: {e}")

    with open(a.salida, "w", encoding="utf-8") as f:
        f.write(texto)
    _, canales = parsear_m3u(texto)
    grupos = len({c.grupo for c in canales})
    print(f"✔ {a.salida}: {len(canales)} canales en {grupos} grupos")


if __name__ == "__main__":
    main()
