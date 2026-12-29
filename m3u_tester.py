#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
m3u_tester.py — Analiza una lista M3U: mide conexión, velocidad y fluidez de
cada canal, le asigna una nota (0-100) y genera una lista nueva ordenada por
los grupos que te interesan + un informe CSV.

Requisitos:  pip install requests
Opcional:    ffprobe (de FFmpeg) en el PATH para resolución/códec/bitrate.

Ejemplos:
  # 1) Ver qué grupos tiene la lista
  python m3u_tester.py lista.m3u --listar-grupos

  # 2) Probar solo los grupos que te interesan (el orden = prioridad)
  python m3u_tester.py lista.m3u -g "deportes,cine,noticias" -o mis_canales.m3u

  # 3) Desde URL (Xtream Codes), 2 conexiones a la vez, con ffprobe y la nota en el nombre
  python m3u_tester.py "http://servidor:8080/get.php?username=U&password=P&type=m3u_plus" \
         -g "ES| DEPORTES,ES| CINE" --hilos 2 --ffprobe --marcar
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from urllib.parse import urljoin

import requests

UA_DEFECTO = "TiviMate/5.1.6 (Android 12)"
# Muchos servidores IPTV solo aceptan User-Agent de apps de IPTV conocidas
UAS_PRESET = {
    "TiviMate": "TiviMate/5.1.6 (Android 12)",
    "IPTV Smarters": "IPTVSmartersPro",
    "ExoPlayer / Media3": "ExoPlayerLib/2.19.1",
    "VLC": "VLC/3.0.20 LibVLC/3.0.20",
    "Kodi": "Kodi/21.1 (Windows NT 10.0; Win64; x64) App_Bitness/64 Version/21.1",
}
ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
BW_RE = re.compile(r'(?<![\w-])BANDWIDTH=(\d+)')
RES_RE = re.compile(r'RESOLUTION=(\d+x\d+)')


# ----------------------------------------------------------------------------
# Modelo
# ----------------------------------------------------------------------------
@dataclass
class Canal:
    nombre: str
    grupo: str
    url: str
    extinf: str
    extras: list = field(default_factory=list)
    # Resultados
    estado: str = "pendiente"
    tipo: str = ""
    latencia: float | None = None       # s hasta recibir cabeceras
    velocidad_mbps: float | None = None  # velocidad de descarga medida
    bitrate_mbps: float | None = None    # bitrate del vídeo
    ratio: float | None = None           # >1 = descarga más rápido que se reproduce
    cortes: float | None = None          # mayor pausa sin recibir datos (s)
    resolucion: str = ""
    codec: str = ""
    nota: int = 0
    calidad: str = ""
    error: str = ""


# ----------------------------------------------------------------------------
# Carga y parseo de la lista
# ----------------------------------------------------------------------------
def cargar_lista(origen: str, ua: str, timeout: float) -> str:
    if origen.lower().startswith(("http://", "https://")):
        r = requests.get(origen, headers={"User-Agent": ua}, timeout=timeout * 3)
        r.raise_for_status()
        return r.content.decode("utf-8", errors="replace")
    with open(origen, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def descargar_xtream(servidor: str, usuario: str, clave: str, ua: str = UA_DEFECTO,
                     incluir_vod: bool = False, formato: str = "ts",
                     timeout: float = 20) -> str:
    """Genera el texto M3U de una cuenta Xtream Codes usando su API (player_api.php).
    Si la API no responde, usa get.php como alternativa."""
    servidor = servidor.strip().rstrip("/")
    if not servidor.lower().startswith(("http://", "https://")):
        servidor = "http://" + servidor
    s = requests.Session()
    s.headers["User-Agent"] = ua
    api = f"{servidor}/player_api.php"
    base = {"username": usuario, "password": clave}

    def pedir(accion=None):
        r = s.get(api, params={**base, **({"action": accion} if accion else {})},
                  timeout=timeout)
        r.raise_for_status()
        return r.json()

    def q(t) -> str:
        return str(t or "").replace('"', "'").strip()

    try:
        info = pedir()
        ui = info.get("user_info", {})
        if str(ui.get("auth")) != "1":
            raise RuntimeError("usuario o contraseña incorrectos")
        if ui.get("status") and ui["status"] != "Active":
            raise RuntimeError(f"cuenta en estado «{ui['status']}»")
        cats = {str(c["category_id"]): c.get("category_name", "")
                for c in pedir("get_live_categories") or []}
        lineas = [f'#EXTM3U url-tvg="{servidor}/xmltv.php?username={usuario}'
                  f'&password={clave}"']
        for st in pedir("get_live_streams") or []:
            grupo = cats.get(str(st.get("category_id")), "Sin grupo")
            lineas.append(f'#EXTINF:-1 tvg-id="{q(st.get("epg_channel_id"))}" '
                          f'tvg-name="{q(st.get("name"))}" tvg-logo="{q(st.get("stream_icon"))}" '
                          f'group-title="{q(grupo)}",{q(st.get("name"))}')
            lineas.append(f"{servidor}/live/{usuario}/{clave}/{st['stream_id']}.{formato}")
        if incluir_vod:
            vcats = {str(c["category_id"]): c.get("category_name", "")
                     for c in pedir("get_vod_categories") or []}
            for st in pedir("get_vod_streams") or []:
                grupo = "VOD - " + vcats.get(str(st.get("category_id")), "Sin grupo")
                ext = st.get("container_extension") or "mp4"
                lineas.append(f'#EXTINF:-1 tvg-name="{q(st.get("name"))}" '
                              f'tvg-logo="{q(st.get("stream_icon"))}" '
                              f'group-title="{q(grupo)}",{q(st.get("name"))}')
                lineas.append(f"{servidor}/movie/{usuario}/{clave}/{st['stream_id']}.{ext}")
        if len(lineas) == 1:
            raise RuntimeError("la cuenta no devolvió canales")
        return "\n".join(lineas) + "\n"
    except (ValueError, requests.RequestException) as e:
        # Plan B: lista completa por get.php
        r = s.get(f"{servidor}/get.php", params={**base, "type": "m3u_plus",
                                                  "output": formato}, timeout=timeout * 3)
        if r.status_code >= 400 or b"#EXTM3U" not in r.content[:200]:
            raise RuntimeError(f"no se pudo obtener la lista (API: {re.sub(r'password=[^&\s]+', 'password=***', str(e))}; "
                               f"get.php: HTTP {r.status_code})") from None
        return r.content.decode("utf-8", errors="replace")


def parsear_m3u(texto: str) -> tuple[str, list[Canal]]:
    cabecera = "#EXTM3U"
    canales: list[Canal] = []
    extinf, extras, grupo_extgrp = None, [], ""

    for linea in texto.splitlines():
        linea = linea.strip().lstrip("\ufeff")
        if not linea:
            continue
        if linea.startswith("#EXTM3U"):
            cabecera = linea  # conserva url-tvg (EPG) si lo hay
        elif linea.startswith("#EXTINF"):
            extinf, extras, grupo_extgrp = linea, [], ""
        elif linea.startswith("#EXTGRP:"):
            grupo_extgrp = linea[8:].strip()
            extras.append(linea)
        elif linea.startswith("#"):
            if extinf:
                extras.append(linea)  # #EXTVLCOPT, #KODIPROP...
        elif extinf:
            attrs = dict(ATTR_RE.findall(extinf))
            resto = ATTR_RE.sub("", extinf)
            nombre = resto.split(",", 1)[1].strip() if "," in resto else ""
            nombre = nombre or attrs.get("tvg-name", "") or linea
            grupo = attrs.get("group-title") or grupo_extgrp or "Sin grupo"
            canales.append(Canal(nombre, grupo.strip(), linea, extinf, extras))
            extinf, extras = None, []
    return cabecera, canales


# ----------------------------------------------------------------------------
# Medición
# ----------------------------------------------------------------------------
def es_hls(url: str, ctype: str, inicio: bytes) -> bool:
    return (".m3u8" in url.lower() or "mpegurl" in ctype.lower()
            or inicio.lstrip().startswith(b"#EXTM3U"))


def medir_directo(r, it, primero: bytes, c: Canal, cfg) -> None:
    """Stream TS/MP4 continuo: lee durante cfg.duracion segundos."""
    total = len(primero)
    t_ini = ultimo = time.perf_counter()
    max_gap = 0.0
    try:
        for chunk in it:
            ahora = time.perf_counter()
            max_gap = max(max_gap, ahora - ultimo)
            ultimo = ahora
            total += len(chunk)
            if ahora - t_ini >= cfg.duracion:
                break
    finally:
        r.close()
    dur = max(time.perf_counter() - t_ini, 1e-3)
    c.velocidad_mbps = total * 8 / dur / 1e6
    c.cortes = max_gap


def medir_hls(s: requests.Session, url: str, texto: str, c: Canal, cfg) -> None:
    """HLS: elige variante, descarga los últimos segmentos y compara
    el tiempo de descarga con su duración (ratio de tiempo real)."""
    if "#EXT-X-STREAM-INF" in texto:
        lineas = texto.splitlines()
        variantes = []
        for i, l in enumerate(lineas):
            if l.startswith("#EXT-X-STREAM-INF"):
                bw, res = BW_RE.search(l), RES_RE.search(l)
                for u in lineas[i + 1:]:
                    u = u.strip()
                    if u and not u.startswith("#"):
                        variantes.append((int(bw.group(1)) if bw else 0,
                                          res.group(1) if res else "",
                                          urljoin(url, u)))
                        break
        if not variantes:
            raise RuntimeError("playlist maestra vacía")
        variantes.sort(key=lambda v: v[0])
        bw, res, url = variantes[-1] if cfg.variante == "max" else variantes[0]
        c.resolucion = res
        c.bitrate_mbps = bw / 1e6 if bw else None
        r = s.get(url, timeout=cfg.timeout)
        r.raise_for_status()
        texto, url = r.text, r.url

    segmentos, dur = [], None
    for l in texto.splitlines():
        l = l.strip()
        if l.startswith("#EXTINF:"):
            try:
                dur = float(l[8:].split(",")[0])
            except ValueError:
                dur = None
        elif l and not l.startswith("#") and dur is not None:
            segmentos.append((dur, urljoin(url, l)))
            dur = None
    if not segmentos:
        raise RuntimeError("HLS sin segmentos")

    total_bytes, total_dur = 0, 0.0
    t_ini = time.perf_counter()
    for d, u in segmentos[-cfg.segmentos:]:  # en directo, los más recientes
        r = s.get(u, timeout=cfg.timeout)
        r.raise_for_status()
        total_bytes += len(r.content)
        total_dur += d
    t = max(time.perf_counter() - t_ini, 1e-3)
    c.velocidad_mbps = total_bytes * 8 / t / 1e6
    if total_dur:
        c.bitrate_mbps = total_bytes * 8 / total_dur / 1e6
        c.ratio = total_dur / t


def ffprobe_info(c: Canal, cfg) -> None:
    cmd = ["ffprobe", "-v", "error", "-user_agent", cfg.ua,
           "-rw_timeout", str(int(cfg.timeout * 1e6)),
           "-show_entries", "stream=codec_type,codec_name,width,height:format=bit_rate",
           "-of", "json", c.url]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=cfg.timeout + 15)
        data = json.loads(out.stdout or "{}")
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return
    for st in data.get("streams", []):
        if st.get("codec_type") == "video":
            c.codec = st.get("codec_name", "")
            if st.get("width") and not c.resolucion:
                c.resolucion = f"{st['width']}x{st['height']}"
            break
    br = data.get("format", {}).get("bit_rate")
    if br and br.isdigit() and not c.bitrate_mbps:
        c.bitrate_mbps = int(br) / 1e6


def cabeceras_canal(c: Canal, ua: str) -> tuple[str, dict]:
    """Devuelve la URL limpia y las cabeceras que usaría VLC para este canal:
    cabeceras típicas de VLC + #EXTVLCOPT / #KODIPROP de la lista + 'url|Clave=valor'."""
    h = {"User-Agent": ua, "Accept": "*/*", "Accept-Language": "es,en;q=0.8",
         "Range": "bytes=0-", "Icy-MetaData": "1", "Connection": "close"}
    url = c.url
    if "|" in url:  # formato Kodi: url|User-Agent=x&Referer=y
        url, _, resto = url.partition("|")
        for par in resto.split("&"):
            k, _, v = par.partition("=")
            if k and v:
                h[requests.utils.unquote(k)] = requests.utils.unquote(v)
    mapa = {"http-user-agent": "User-Agent", "http-referrer": "Referer",
            "http-referer": "Referer", "http-origin": "Origin", "http-cookie": "Cookie"}
    for e in getattr(c, "extras", []) or []:
        if e.startswith("#EXTVLCOPT:"):
            k, _, v = e[11:].partition("=")
            if k.strip().lower() in mapa and v.strip():
                h[mapa[k.strip().lower()]] = v.strip()
        elif e.startswith("#KODIPROP:") and "stream_headers=" in e:
            for par in e.split("stream_headers=", 1)[1].split("&"):
                k, _, v = par.partition("=")
                if k and v:
                    h[requests.utils.unquote(k)] = requests.utils.unquote(v)
    return url, h


def medir_socket(url: str, cab: dict, c: Canal, cfg, saltos: int = 0) -> None:
    """Plan B sin 'requests': socket directo y parseo tolerante (ICY, cabeceras raras)."""
    import socket
    import ssl
    from urllib.parse import urlsplit

    u = urlsplit(url)
    puerto = u.port or (443 if u.scheme == "https" else 80)
    ruta = (u.path or "/") + (f"?{u.query}" if u.query else "")
    t0 = time.perf_counter()
    sock = socket.create_connection((u.hostname, puerto), timeout=cfg.timeout)
    try:
        if u.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        host = u.hostname + (f":{u.port}" if u.port else "")
        lineas = [f"GET {ruta} HTTP/1.1", f"Host: {host}"]
        lineas += [f"{k}: {v}" for k, v in cab.items()]
        sock.sendall(("\r\n".join(lineas) + "\r\n\r\n").encode("latin-1", "replace"))
        buf = b""
        while b"\r\n\r\n" not in buf and b"\n\n" not in buf and len(buf) < 65536:
            d = sock.recv(8192)
            if not d:
                break
            buf += d
        c.latencia = time.perf_counter() - t0
        if not buf:
            raise RuntimeError("el servidor cerró sin responder")
        sep = b"\r\n\r\n" if b"\r\n\r\n" in buf else b"\n\n"
        if buf[:4] in (b"HTTP", b"ICY "):
            cabecera, _, cuerpo = buf.partition(sep)
            primera = cabecera.split(b"\n", 1)[0].decode("latin-1", "replace").strip()
            partes = primera.split()
            codigo = int(partes[1]) if len(partes) > 1 and partes[1].isdigit() else 200
            if 300 <= codigo < 400 and saltos < 5:
                m = re.search(rb"(?im)^location:\s*(\S+)", cabecera)
                if m:
                    sock.close()
                    return medir_socket(urljoin(url, m.group(1).decode()), cab, c, cfg,
                                        saltos + 1)
            if codigo >= 400:
                raise RuntimeError(f"HTTP {codigo} ({primera})")
        else:
            cuerpo = buf  # respuesta sin cabeceras (stream TS crudo)
        if cuerpo.lstrip().startswith(b"#EXTM3U"):
            raise RuntimeError("HLS servido de forma no estándar")
        total, t_ini = len(cuerpo), time.perf_counter()
        ultimo, max_gap = t_ini, 0.0
        while time.perf_counter() - t_ini < cfg.duracion:
            d = sock.recv(65536)
            if not d:
                break
            ahora = time.perf_counter()
            max_gap, ultimo = max(max_gap, ahora - ultimo), ahora
            total += len(d)
        if total == 0:
            raise RuntimeError("sin datos")
        dur = max(time.perf_counter() - t_ini, 1e-3)
        c.tipo = "TS/directo"
        c.velocidad_mbps = total * 8 / dur / 1e6
        c.cortes = max_gap
    finally:
        sock.close()


def _probar_requests(c: Canal, url: str, cab: dict, cfg) -> None:
    s = requests.Session()
    s.headers.update(cab)
    try:
        t0 = time.perf_counter()
        r = s.get(url, stream=True, timeout=(cfg.timeout, cfg.timeout))
        c.latencia = time.perf_counter() - t0
        if r.status_code >= 400:
            r.close()
            raise RuntimeError(f"HTTP {r.status_code}")
        it = r.iter_content(chunk_size=64 * 1024)
        primero = next(it, b"")
        if not primero:
            raise RuntimeError("sin datos")
        if es_hls(r.url, r.headers.get("Content-Type", ""), primero):
            c.tipo = "HLS"
            buf = bytearray(primero)
            for ch in it:
                buf += ch
                if len(buf) > 2_000_000:
                    break
            r.close()
            s.headers.pop("Range", None)
            medir_hls(s, r.url, buf.decode("utf-8", "replace"), c, cfg)
        else:
            c.tipo = "TS/directo"
            medir_directo(r, it, primero, c, cfg)
    finally:
        s.close()


def probar_canal(c: Canal, cfg) -> Canal:
    pausa = getattr(cfg, "pausa", 0) or 0
    url, cab = cabeceras_canal(c, cfg.ua)
    for intento in range(cfg.reintentos + 1):
        if pausa or intento:
            time.sleep(max(pausa, 2 if intento else 0))  # deja liberar la conexión anterior
        try:
            try:
                try:
                    _probar_requests(c, url, cab, cfg)
                except RuntimeError as e0:
                    # Cuentas Xtream que solo permiten HLS: /live/u/p/123.ts → .m3u8
                    if (str(e0) in ("HTTP 401", "HTTP 403") and "/live/" in url
                            and url.endswith(".ts")):
                        time.sleep(1)
                        _probar_requests(c, url[:-3] + ".m3u8", cab, cfg)
                        c.tipo = "HLS (.m3u8)"
                    else:
                        raise
            except (requests.exceptions.ConnectionError,
                    requests.exceptions.ChunkedEncodingError,
                    requests.exceptions.ContentDecodingError,
                    requests.exceptions.InvalidHeader) as e1:
                # Servidores con respuestas no estándar: plan B con socket
                try:
                    medir_socket(url, cab, c, cfg)
                except Exception as e2:  # noqa: BLE001
                    raise RuntimeError(f"{type(e1).__name__}: {e1} | socket: {e2}") from e2
            if cfg.ffprobe:
                ffprobe_info(c, cfg)
            if c.ratio is None and c.bitrate_mbps and c.velocidad_mbps:
                c.ratio = c.velocidad_mbps / c.bitrate_mbps
            c.estado, c.error = "ok", ""
            break
        except Exception as e:  # noqa: BLE001
            msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
            c.estado, c.error = "caído", msg[:300]
    calificar(c)
    return c


def calificar(c: Canal) -> None:
    """Nota 0-100: 70 puntos de fluidez + 30 de latencia."""
    if c.estado != "ok":
        c.nota, c.calidad = 0, "Caído"
        return
    if c.ratio is not None:
        # 3 veces más rápido que el tiempo real = fluidez máxima
        fluidez = min(c.ratio / 3, 1) * 70
    else:
        vel = c.velocidad_mbps or 0
        gap = c.cortes or 0
        f_gap = 1 if gap <= 0.5 else max(0.0, 1 - (gap - 0.5) / 3)
        fluidez = 70 * f_gap * min(vel / 1.5, 1)
    lat = c.latencia if c.latencia is not None else 5
    latencia = 30 if lat <= 0.5 else max(0.0, 30 * (1 - (lat - 0.5) / 3))
    c.nota = round(fluidez + latencia)

    if c.ratio is not None and c.ratio < 1:
        c.nota = min(c.nota, 35)
        c.calidad = "Mala"  # descarga más lento de lo que se reproduce → cortes
    elif c.nota >= 80:
        c.calidad = "Excelente"
    elif c.nota >= 60:
        c.calidad = "Buena"
    elif c.nota >= 40:
        c.calidad = "Regular"
    else:
        c.calidad = "Mala"


# ----------------------------------------------------------------------------
# Salida
# ----------------------------------------------------------------------------
def prioridad(grupo: str, patrones: list[str]) -> int | None:
    g = grupo.lower()
    for i, p in enumerate(patrones):
        if p in g:
            return i
    return None


def num(x, dec=2) -> str:
    return "" if x is None else f"{x:.{dec}f}".replace(".", ",")


def guardar_m3u(ruta: str, cabecera: str, canales: list[Canal], marcar: bool) -> None:
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(cabecera + "\n")
        for c in canales:
            extinf = c.extinf
            if marcar:
                i = extinf.rfind(c.nombre)
                if i != -1:
                    extinf = (extinf[:i] + f"{c.nombre} [{c.calidad} {c.nota}]"
                              + extinf[i + len(c.nombre):])
            f.write(extinf + "\n")
            for e in c.extras:
                f.write(e + "\n")
            f.write(c.url + "\n")


def guardar_csv(ruta: str, canales: list[Canal]) -> None:
    # ';' y BOM para que Excel en español lo abra bien
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Grupo", "Canal", "Calidad", "Nota", "Tipo", "Latencia (s)",
                    "Velocidad (Mbps)", "Bitrate (Mbps)", "Ratio tiempo real",
                    "Mayor corte (s)", "Resolución", "Códec", "Error", "URL"])
        for c in canales:
            w.writerow([c.grupo, c.nombre, c.calidad, c.nota, c.tipo,
                        num(c.latencia), num(c.velocidad_mbps), num(c.bitrate_mbps),
                        num(c.ratio), num(c.cortes), c.resolucion, c.codec,
                        c.error, c.url])


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="Prueba y ordena canales de una lista M3U.")
    ap.add_argument("origen", help="Archivo .m3u/.m3u8 o URL")
    ap.add_argument("-g", "--grupos", default="",
                    help='Grupos que te interesan, separados por comas, en orden de '
                         'prioridad. Coincidencia parcial sin mayúsculas: "deport,cine"')
    ap.add_argument("-x", "--excluir", default="",
                    help="Palabras que excluyen grupos o canales (p. ej. 'xxx,adult')")
    ap.add_argument("-o", "--salida", default="canales_ordenados.m3u")
    ap.add_argument("--csv", default="informe_canales.csv")
    ap.add_argument("--listar-grupos", action="store_true",
                    help="Solo muestra los grupos y cuántos canales tienen")
    ap.add_argument("--hilos", type=int, default=1,
                    help="Canales probados a la vez (cuidado: muchos proveedores "
                         "solo permiten 1-2 conexiones)")
    ap.add_argument("--duracion", type=float, default=6,
                    help="Segundos de lectura en streams TS")
    ap.add_argument("--segmentos", type=int, default=3,
                    help="Segmentos HLS a descargar")
    ap.add_argument("--variante", choices=["max", "min"], default="max",
                    help="Calidad HLS a probar si hay varias")
    ap.add_argument("--timeout", type=float, default=8)
    ap.add_argument("--reintentos", type=int, default=1)
    ap.add_argument("--nota-minima", type=int, default=1,
                    help="Nota mínima para entrar en la lista de salida (0 = incluir caídos)")
    ap.add_argument("--max", type=int, default=0, help="Probar solo los N primeros")
    ap.add_argument("--ffprobe", action="store_true",
                    help="Usar ffprobe para resolución/códec (más lento)")
    ap.add_argument("--marcar", action="store_true",
                    help="Añade [Calidad nota] al nombre del canal")
    ap.add_argument("--pausa", type=float, default=2,
                    help="Segundos de espera entre canales (límite de conexiones)")
    ap.add_argument("--ua", default=UA_DEFECTO, help="User-Agent")
    cfg = ap.parse_args()

    if cfg.ffprobe and not shutil.which("ffprobe"):
        print("⚠ No encuentro ffprobe en el PATH; sigo sin él.")
        cfg.ffprobe = False

    print("Cargando lista…")
    cabecera, canales = parsear_m3u(cargar_lista(cfg.origen, cfg.ua, cfg.timeout))
    print(f"{len(canales)} canales encontrados.")

    if cfg.listar_grupos:
        for g, n in sorted(Counter(c.grupo for c in canales).items()):
            print(f"{n:6d}  {g}")
        return

    patrones = [p.strip().lower() for p in cfg.grupos.split(",") if p.strip()]
    excluir = [p.strip().lower() for p in cfg.excluir.split(",") if p.strip()]

    sel = []
    for c in canales:
        texto = f"{c.grupo} {c.nombre}".lower()
        if any(x in texto for x in excluir):
            continue
        if patrones and prioridad(c.grupo, patrones) is None:
            continue
        sel.append(c)
    if cfg.max:
        sel = sel[:cfg.max]
    if not sel:
        sys.exit("Ningún canal coincide con los grupos indicados. Usa --listar-grupos.")

    print(f"Probando {len(sel)} canales con {cfg.hilos} hilo(s)… (Ctrl+C para parar y guardar)\n")
    lock, hechos = threading.Lock(), 0
    pool = ThreadPoolExecutor(max_workers=cfg.hilos)
    futuros = [pool.submit(probar_canal, c, cfg) for c in sel]
    try:
        for fut in as_completed(futuros):
            c = fut.result()
            with lock:
                hechos += 1
                extra = f"  ({c.error})" if c.error else (
                    f"  {num(c.velocidad_mbps, 1)} Mbps"
                    + (f", x{num(c.ratio, 1)}" if c.ratio else ""))
                print(f"[{hechos:>4}/{len(sel)}] {c.calidad:<9} {c.nota:>3}  "
                      f"{c.grupo[:25]:<25} | {c.nombre[:40]}{extra}")
    except KeyboardInterrupt:
        print("\nInterrumpido: guardo lo probado hasta ahora…")
        pool.shutdown(wait=False, cancel_futures=True)
    else:
        pool.shutdown()

    probados = [c for c in sel if c.estado != "pendiente"]
    clave_grupo = (lambda c: (prioridad(c.grupo, patrones), c.grupo)) if patrones \
        else (lambda c: (0, c.grupo.lower()))
    probados.sort(key=lambda c: (clave_grupo(c), -c.nota, c.nombre.lower()))

    salida = [c for c in probados if c.nota >= cfg.nota_minima]
    guardar_m3u(cfg.salida, cabecera, salida, cfg.marcar)
    guardar_csv(cfg.csv, probados)

    print("\nResumen por grupo:")
    por_grupo = defaultdict(list)
    for c in probados:
        por_grupo[c.grupo].append(c)
    for g, cs in sorted(por_grupo.items(), key=lambda kv: clave_grupo(kv[1][0])):
        ok = [c for c in cs if c.estado == "ok"]
        media = sum(c.nota for c in ok) / len(ok) if ok else 0
        print(f"  {g[:40]:<40} {len(ok):>4}/{len(cs):<4} funcionan · nota media {media:.0f}")
    print(f"\n✔ Lista: {cfg.salida} ({len(salida)} canales)\n✔ Informe: {cfg.csv}")


if __name__ == "__main__":
    main()
