#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
diagnostico_canal.py — Prueba UNA URL de canal de varias formas y muestra qué
responde el servidor, para saber por qué falla.

Uso:
  python diagnostico_canal.py "http://servidor:8080/live/usuario/clave/12345.ts"
  python diagnostico_canal.py "URL" --ua "MiReproductor/1.0" --referer "http://web.com/"
  python diagnostico_canal.py lista.m3u      (prueba el primer canal en directo de la lista)
"""
import argparse
import re
import socket
import ssl
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import requests

from m3u_tester import UA_DEFECTO, Canal, cabeceras_canal, parsear_m3u, probar_canal


def linea(t=""):
    print(t)


def prueba_requests(url, cab, timeout, titulo):
    linea(f"\n=== {titulo} ===")
    try:
        t0 = time.perf_counter()
        r = requests.get(url, headers=cab, stream=True, timeout=(timeout, timeout))
        linea(f"Estado: HTTP {r.status_code} {r.reason}  ({time.perf_counter() - t0:.2f}s)")
        if r.history:
            linea("Redirecciones: " + " -> ".join(str(h.status_code) for h in r.history)
                  + f" -> {r.url[:80]}")
        for k in ("Content-Type", "Content-Length", "Server", "Location"):
            if k in r.headers:
                linea(f"{k}: {r.headers[k]}")
        datos, t0 = b"", time.perf_counter()
        for ch in r.iter_content(65536):
            datos += ch
            if len(datos) > 500_000 or time.perf_counter() - t0 > 4:
                break
        r.close()
        linea(f"Recibidos: {len(datos)} bytes en {time.perf_counter() - t0:.1f}s")
        linea(f"Primeros bytes: {datos[:40]!r}")
    except Exception as e:  # noqa: BLE001
        linea(f"ERROR: {type(e).__name__}: {e}")


def prueba_socket(url, cab, timeout):
    linea("\n=== Socket directo (respuesta en bruto) ===")
    u = urlsplit(url)
    try:
        s = socket.create_connection((u.hostname, u.port or (443 if u.scheme == "https"
                                                             else 80)), timeout=timeout)
        if u.scheme == "https":
            s = ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname)
        ruta = (u.path or "/") + (f"?{u.query}" if u.query else "")
        host = u.hostname + (f":{u.port}" if u.port else "")
        req = [f"GET {ruta} HTTP/1.1", f"Host: {host}"] + [f"{k}: {v}" for k, v in cab.items()]
        s.sendall(("\r\n".join(req) + "\r\n\r\n").encode("latin-1", "replace"))
        buf = s.recv(4096)
        s.close()
        cabecera = buf.split(b"\r\n\r\n")[0][:800].decode("latin-1", "replace")
        linea(cabecera if cabecera.strip() else "(el servidor no envió nada)")
    except Exception as e:  # noqa: BLE001
        linea(f"ERROR: {type(e).__name__}: {e}")


UAS = {
    "VLC": "VLC/3.0.20 LibVLC/3.0.20",
    "Navegador": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Kodi": "Kodi/21.1 (Windows NT 10.0; Win64; x64) App_Bitness/64 Version/21.1",
    "TiviMate": "TiviMate/5.1.6 (Android 12)",
    "IPTV Smarters": "IPTVSmartersPro",
    "ExoPlayer": "ExoPlayerLib/2.19.1",
    "okhttp": "okhttp/4.12.0",
    "FFmpeg": "Lavf/61.7.100",
}


def estado(url, ua, timeout):
    try:
        r = requests.get(url, headers={"User-Agent": ua}, stream=True,
                         timeout=(timeout, timeout))
        cod = r.status_code
        datos = next(r.iter_content(4096), b"") if cod < 400 else b""
        r.close()
        return f"HTTP {cod}" + (f", {len(datos)} bytes recibidos" if datos else "")
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}"


def info_cuenta(url, timeout):
    linea("\n=== Cuenta Xtream (player_api.php) ===")
    m = re.match(r"(https?://[^/]+)/live/([^/]+)/([^/]+)/", url)
    if not m:
        linea("La URL no tiene formato Xtream (/live/usuario/clave/).")
        return
    base, user, clave = m.groups()
    try:
        r = requests.get(f"{base}/player_api.php",
                         params={"username": user, "password": clave},
                         headers={"User-Agent": UAS["VLC"]}, timeout=timeout)
        linea(f"HTTP {r.status_code}")
        ui = r.json().get("user_info", {})
        if not ui:
            linea(f"Respuesta sin user_info: {r.text[:150]!r}")
            return
        exp = ui.get("exp_date")
        if exp and str(exp).isdigit():
            exp = time.strftime("%d/%m/%Y", time.localtime(int(exp)))
        linea(f"Estado cuenta: {ui.get('status')}  ·  caduca: {exp}  ·  "
              f"auth: {ui.get('auth')}")
        linea(f"Conexiones activas: {ui.get('active_cons')} de {ui.get('max_connections')}")
        linea(f"Formatos permitidos: {ui.get('allowed_output_formats')}")
    except Exception as e:  # noqa: BLE001
        linea(f"ERROR: {type(e).__name__}: {e}")


def variantes(url, timeout):
    linea("\n=== Formatos y User-Agent ===")
    urls = {"ts": url}
    if url.endswith(".ts"):
        urls["m3u8"] = url[:-3] + ".m3u8"
        urls["sin extensión"] = url[:-3]
    for nombre, u in urls.items():
        linea(f"  .{nombre:<14} con VLC        → {estado(u, UAS['VLC'], timeout)}")
        time.sleep(1.5)
    for nombre, ua in UAS.items():
        if nombre == "VLC":
            continue
        linea(f"  .ts             con {nombre:<11}→ {estado(url, ua, timeout)}")
        time.sleep(1.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--ua", default=UA_DEFECTO)
    ap.add_argument("--referer", default="")
    ap.add_argument("--timeout", type=float, default=10)
    ap.add_argument("--n", type=int, default=1, help="Con una lista: nº de canal en directo")
    a = ap.parse_args()

    origen = a.url.strip()
    if not origen.lower().startswith(("http://", "https://")):
        with open(origen, encoding="utf-8", errors="replace") as f:
            _, canales = parsear_m3u(f.read())
        vivos = [c for c in canales if "/movie/" not in c.url and "/series/" not in c.url]
        canal = vivos[a.n - 1]
        linea(f"Canal: {canal.nombre}  (grupo {canal.grupo})")
    else:
        canal = Canal("prueba", "", origen, "#EXTINF:-1,prueba")
    if a.referer:
        canal.extras.append(f"#EXTVLCOPT:http-referrer={a.referer}")
    url, cab = cabeceras_canal(canal, a.ua)
    oculta = re.sub(r"/(live|movie|series)/[^/]+/[^/]+/", r"/\1/USUARIO/CLAVE/", url)
    linea(f"URL: {oculta[:100]}")

    prueba_requests(url, {"User-Agent": "python-requests"}, a.timeout,
                    "1) requests básico (como la versión anterior)")
    prueba_requests(url, cab, a.timeout, "2) requests con cabeceras tipo VLC")
    prueba_socket(url, cab, a.timeout)

    info_cuenta(url, a.timeout)
    variantes(url, a.timeout)

    linea("\n=== 4) Prueba completa del editor ===")
    cfg = SimpleNamespace(ua=a.ua, timeout=a.timeout, duracion=4, segmentos=2,
                          variante="max", reintentos=0, ffprobe=False, pausa=0)
    c = probar_canal(canal, cfg)
    linea(f"Resultado: {c.calidad} (nota {c.nota})  tipo={c.tipo}  "
          f"velocidad={c.velocidad_mbps and round(c.velocidad_mbps, 2)} Mbps")
    if c.error:
        linea(f"Error: {c.error}")
    linea("\nCopia todo este texto si necesitas ayuda.")


if __name__ == "__main__":
    main()
