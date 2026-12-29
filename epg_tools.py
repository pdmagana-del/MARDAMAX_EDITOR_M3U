#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
epg_tools.py — Utilidades de EPG (XMLTV) y logos para el editor M3U.

  · Carga XMLTV desde URL o archivo (.xml o .xml.gz) de forma eficiente
  · Guarda de cada canal: nombres, logo y qué emite ahora / a continuación
  · Sugiere el tvg-id de cada canal comparando nombres (con % de confianza)
  · Busca logos en el repositorio público tv-logo/tv-logos de GitHub

Solo usa la librería estándar + requests (nada compilado).
"""
from __future__ import annotations

import gzip
import io
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import requests

# ----------------------------------------------------------------------------
# Normalización de nombres
# ----------------------------------------------------------------------------
_PREFIJO_PAIS = re.compile(r"^\s*[\|\[\(]?\s*[a-z]{2,3}\s*[\|\]\):\-]+\s*")
_RUIDO = re.compile(
    r"\b(fhd|uhd|hd|sd|4k|8k|hevc|h\s?265|h\s?264|1080[pi]?|720p?|2160p?|50\s?fps|60\s?fps|"
    r"backup|bk|vip|raw|hq|lq|ott|multi(audio)?|dual|vo|vose|ᴴᴰ|tv\s?hd)\b")


_SINONIMOS = [
    (r"\bnat\s*geo(graphic)?\b", " national geographic "),
    (r"\bngc?\b(?=\s+wild|\s*$)", " national geographic "),
    (r"\b24\s*h\b", " 24 horas "),
    (r"\btve\s*1\b", " la 1 "),
    (r"\bla\s*2\b", " la 2 "),
    (r"\bdisc(overy)?\s*ch(annel)?\b", " discovery "),
    (r"\bfox\s*life\b", " fox life "),
]


def normalizar(nombre: str) -> str:
    t = unicodedata.normalize("NFKD", str(nombre or ""))
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).lower()
    t = _PREFIJO_PAIS.sub("", t)
    t = re.sub(r"\bm\s*\+", " movistar ", t)          # M+ → Movistar
    t = re.sub(r"movistar\s*\+", " movistar ", t)
    t = re.sub(r"\+\s*(\d)", r" mas\1 ", t)           # +1 (diferido) → mas1
    t = re.sub(r"[\(\[].*?[\)\]]", " ", t)            # (backup) [1080p]…
    for patron, cambio in _SINONIMOS:
        t = re.sub(patron, cambio, t)
    t = re.sub(r"\.[a-z]{2}$", " ", t)                # ids tipo 'LaLiga.es'
    t = re.sub(r"[^a-z0-9]+", " ", t)
    t = _RUIDO.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def puntuar(a: str, b: str) -> int:
    """Parecido 0-100 entre dos nombres ya normalizados."""
    if not a or not b:
        return 0
    if a == b:
        return 100
    ta, tb = set(a.split()), set(b.split())
    jac = len(ta & tb) / len(ta | tb)
    seq = SequenceMatcher(None, a, b).ratio()
    srt = SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
    p = max(seq, srt, jac)
    # Números distintos = canal distinto (LaLiga TV 2 ≠ LaLiga TV 3)
    na = {x for x in ta if any(c.isdigit() for c in x)}
    nb = {x for x in tb if any(c.isdigit() for c in x)}
    if na != nb:
        p *= 0.7
    # Palabras que sobran o faltan (National Geographic ≠ National Geographic Wild)
    if ta != tb:
        p *= 0.75 + 0.25 * jac
    return round(p * 100)


# ----------------------------------------------------------------------------
# XMLTV
# ----------------------------------------------------------------------------
def _hora(t: str | None) -> datetime | None:
    if not t:
        return None
    t = t.strip()
    try:
        base = datetime.strptime(t[:14], "%Y%m%d%H%M%S")
    except ValueError:
        return None
    m = re.search(r"([+-])(\d{2})(\d{2})$", t)
    if m:
        off = timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
        tz = timezone(off if m.group(1) == "+" else -off)
    else:
        tz = timezone.utc
    return base.replace(tzinfo=tz)


def _abrir(datos: bytes):
    if datos[:2] == b"\x1f\x8b":
        return gzip.GzipFile(fileobj=io.BytesIO(datos))
    return io.BytesIO(datos)


def descargar(url: str, ua: str, timeout: float = 60) -> bytes:
    r = requests.get(url, headers={"User-Agent": ua}, timeout=timeout)
    r.raise_for_status()
    return r.content


def parsear_xmltv(datos: bytes, epg: dict | None = None, fuente: str = "") -> dict:
    """Lee un XMLTV y lo añade a `epg`:
       epg = {"canales": {id: {"nombres": [...], "icono": str, "fuente": str}},
              "ahora": {id: str}, "siguiente": {id: str}}"""
    epg = epg or {"canales": {}, "ahora": {}, "siguiente": {}}
    ahora = datetime.now(timezone.utc)
    sig_ini: dict[str, datetime] = {}
    for _, el in ET.iterparse(_abrir(datos), events=("end",)):
        if el.tag == "channel":
            cid = el.get("id") or ""
            if cid:
                nombres = [n.text.strip() for n in el.findall("display-name") if n.text]
                ic = el.find("icon")
                c = epg["canales"].setdefault(cid, {"nombres": [], "icono": "",
                                                    "fuente": fuente})
                c["nombres"] += [n for n in nombres if n not in c["nombres"]]
                if ic is not None and ic.get("src") and not c["icono"]:
                    c["icono"] = ic.get("src")
            el.clear()
        elif el.tag == "programme":
            cid = el.get("channel") or ""
            ini, fin = _hora(el.get("start")), _hora(el.get("stop"))
            if cid and ini and fin and fin > ahora:
                tit = el.findtext("title") or "(sin título)"
                texto = f"{tit}  ({ini.astimezone():%H:%M}-{fin.astimezone():%H:%M})"
                if ini <= ahora:
                    epg["ahora"][cid] = texto
                elif cid not in sig_ini or ini < sig_ini[cid]:
                    sig_ini[cid] = ini
                    epg["siguiente"][cid] = texto
            el.clear()
    return epg


# ----------------------------------------------------------------------------
# Emparejado canal ↔ EPG
# ----------------------------------------------------------------------------
class Emparejador:
    """Índice de nombres para sugerir el id más parecido de una colección
    {id: [nombres]} sin comparar contra todos (filtra por palabras comunes)."""

    def __init__(self, colecc: dict[str, list[str]]):
        self.nombres: list[tuple[str, str]] = []  # (id, nombre normalizado)
        self.indice: dict[str, set[int]] = defaultdict(set)
        for cid, nombres in colecc.items():
            for n in set([*nombres, cid]):
                nn = normalizar(n)
                if not nn:
                    continue
                k = len(self.nombres)
                self.nombres.append((cid, nn))
                for tok in nn.split():
                    self.indice[tok].add(k)
        limite = max(50, len(self.nombres) // 20)
        self.comunes = {t for t, s in self.indice.items() if len(s) > limite}

    def sugerir(self, nombre: str) -> tuple[str, int]:
        nn = normalizar(nombre)
        if not nn:
            return "", 0
        cuenta: dict[int, int] = defaultdict(int)
        for tok in nn.split():
            if tok in self.comunes:
                continue
            for k in self.indice.get(tok, ()):
                cuenta[k] += 1
        if not cuenta:  # solo palabras comunes: usa todas las que coincidan
            for tok in nn.split():
                for k in self.indice.get(tok, ()):
                    cuenta[k] += 1
        mejores = sorted(cuenta, key=cuenta.get, reverse=True)[:300]
        mejor, punt = "", 0
        for k in mejores:
            cid, cand = self.nombres[k]
            p = puntuar(nn, cand)
            if p > punt:
                mejor, punt = cid, p
                if p == 100:
                    break
        return mejor, punt

    def buscar(self, texto: str, n: int = 30) -> list[tuple[str, int]]:
        """Para el buscador manual: los n ids más parecidos al texto."""
        nn = normalizar(texto)
        vistos: dict[str, int] = {}
        for cid, cand in self.nombres:
            p = 100 if nn and nn in cand else puntuar(nn, cand)
            if p > vistos.get(cid, 0):
                vistos[cid] = p
        return sorted(vistos.items(), key=lambda x: -x[1])[:n]


# ----------------------------------------------------------------------------
# Logos: repositorio tv-logo/tv-logos (GitHub)
# ----------------------------------------------------------------------------
TVLOGOS_API = "https://api.github.com/repos/tv-logo/tv-logos/contents/countries/{pais}"


def logos_tvlogos(pais: str = "spain", ua: str = "Mozilla/5.0") -> dict[str, str]:
    """Devuelve {nombre legible: url_png} de la carpeta del país en tv-logos."""
    r = requests.get(TVLOGOS_API.format(pais=pais), timeout=30,
                     headers={"User-Agent": ua, "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    logos = {}
    for f in r.json():
        nombre = f.get("name", "")
        if f.get("type") == "file" and nombre.lower().endswith((".png", ".svg", ".jpg")):
            legible = re.sub(r"-(es|[a-z]{2})$", "", nombre.rsplit(".", 1)[0])
            logos[legible.replace("-", " ")] = f.get("download_url", "")
    return logos


# ----------------------------------------------------------------------------
# Agrupado automático de canales por nombre
# ----------------------------------------------------------------------------
_ETIQUETAS_VISIBLES = re.compile(
    r"(?i)\b(fhd|uhd|hd|sd|4k|8k|hevc|h\.?265|h\.?264|hdr|1080[pi]?|720p?|2160p?|"
    r"50\s?fps|60\s?fps|backup|bk|vip|raw|hq|lq|ott|multi(audio)?|dual)\b|ᴴᴰ|ᵁᴴᴰ")
_PREFIJO_VISIBLE = re.compile(r"^\s*([\|\[\(]\s*[A-Za-z]{2,3}\s*[\|\]\)]|[A-Za-z]{2,3}\s*[:\-|])\s*")


def limpiar_visible(nombre: str) -> str:
    """Nombre legible sin país ni etiquetas de calidad: '|ES| M+ LaLiga TV FHD' → 'M+ LaLiga TV'."""
    t = _PREFIJO_VISIBLE.sub("", str(nombre or ""))
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", t)       # (En Pruebas), [Backup]…
    t = _ETIQUETAS_VISIBLES.sub(" ", t)
    t = re.sub(r"\s*[\|\-–·:]+\s*$", "", t)           # separadores colgando al final
    return re.sub(r"\s+", " ", t).strip(" -|·") or str(nombre or "").strip()


def agrupar_similares(nombres: dict, umbral: int = 90) -> list[list]:
    """Agrupa ids cuyos nombres son iguales o parecidos (≥ umbral).
    `nombres` = {id: nombre}. Devuelve listas de ids (de mayor a menor)."""
    claves: dict[str, list] = defaultdict(list)
    for i, n in nombres.items():
        k = normalizar(n) or str(n).lower().strip()
        claves[k].append(i)
    lista = list(claves)
    padre = list(range(len(lista)))

    def raiz(x):
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    if umbral < 100:
        indice: dict[str, set[int]] = defaultdict(set)
        for k, clave in enumerate(lista):
            for tok in clave.split():
                indice[tok].add(k)
        limite = max(30, len(lista) // 15)
        for k, clave in enumerate(lista):
            cand = set()
            for tok in clave.split():
                if len(indice[tok]) <= limite:
                    cand |= indice[tok]
            for j in cand:
                if j > k and raiz(j) != raiz(k) and puntuar(clave, lista[j]) >= umbral:
                    padre[raiz(j)] = raiz(k)
    grupos: dict[int, list] = defaultdict(list)
    for k, clave in enumerate(lista):
        grupos[raiz(k)].extend(claves[clave])
    return sorted(grupos.values(), key=len, reverse=True)


def nombre_de_grupo(nombres_canales: list[str]) -> str:
    """El nombre limpio más repetido del grupo (si empatan, el más corto)."""
    from collections import Counter
    limpios = Counter(limpiar_visible(n) for n in nombres_canales)
    return sorted(limpios.items(), key=lambda kv: (-kv[1], len(kv[0])))[0][0]


# ----------------------------------------------------------------------------
# Idioma / país del canal
# ----------------------------------------------------------------------------
IDIOMAS = {
    "ES": "España", "LAT": "Latino", "MX": "México", "AR": "Argentina", "CO": "Colombia",
    "CL": "Chile", "PE": "Perú", "VE": "Venezuela", "UK": "Reino Unido", "US": "Estados Unidos",
    "EN": "Inglés", "CA": "Canadá", "IE": "Irlanda", "FR": "Francia", "BE": "Bélgica",
    "CH": "Suiza", "IT": "Italia", "DE": "Alemania", "AT": "Austria", "PT": "Portugal",
    "BR": "Brasil", "NL": "Países Bajos", "PL": "Polonia", "RO": "Rumanía", "TR": "Turquía",
    "GR": "Grecia", "AL": "Albania", "RU": "Rusia", "UA": "Ucrania", "SE": "Suecia",
    "NO": "Noruega", "DK": "Dinamarca", "FI": "Finlandia", "CZ": "Chequia", "HU": "Hungría",
    "BG": "Bulgaria", "RS": "Serbia", "HR": "Croacia", "EXYU": "Ex-Yugoslavia", "IN": "India",
    "PK": "Pakistán", "ARAB": "Árabe", "MA": "Marruecos", "AF": "África", "CAT": "Cataluña",
}
_ALIAS_IDIOMA = {"GB": "UK", "LATAM": "LAT", "LATINO": "LAT", "SPA": "ES", "ESP": "ES",
                 "EX-YU": "EXYU", "AR-AB": "ARAB"}
_IDIOMA_INICIO = re.compile(r"^\s*[\|\[\(]?\s*([A-Za-z]{2,5}(?:-[A-Za-z]{2})?)\s*[\|\]\):\-]")
_IDIOMA_FINAL = re.compile(r"[\(\[\|]\s*([A-Za-z]{2,5})\s*[\)\]\|]\s*$")


def detectar_idioma(nombre: str, grupo: str = "") -> str:
    """Código de idioma/país del canal ('ES', 'UK'…) o '' si no se reconoce.
    Mira el prefijo o sufijo del nombre ('|ES| …', '… (ES)') y luego el del grupo ('ES - FUTBOL')."""
    for texto in (nombre, grupo):
        for patron in (_IDIOMA_INICIO, _IDIOMA_FINAL):
            m = patron.search(str(texto or ""))
            if m:
                cod = m.group(1).upper()
                cod = _ALIAS_IDIOMA.get(cod, cod)
                if cod in IDIOMAS:
                    return cod
    return ""


def agrupar_por_idioma_y_nombre(nombres: dict, idiomas: dict, umbral: int = 90) -> list[list]:
    """Como agrupar_similares, pero sin mezclar canales de distinto idioma."""
    por_idioma: dict[str, dict] = defaultdict(dict)
    for i, n in nombres.items():
        por_idioma[idiomas.get(i, "")][i] = n
    grupos = []
    for subconjunto in por_idioma.values():
        grupos.extend(agrupar_similares(subconjunto, umbral))
    return sorted(grupos, key=len, reverse=True)
