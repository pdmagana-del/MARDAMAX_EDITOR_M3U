#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
editor_m3u.py — Editor visual de listas M3U con prueba de calidad.

  · Carga una lista (archivo, URL o proyecto guardado)
  · Prueba la velocidad/fluidez de los canales que elijas
  · Crea, renombra, ordena y borra grupos
  · Mueve canales entre grupos y ordénalos dentro de cada grupo
  · Exporta la nueva lista .m3u (y un CSV / proyecto .json para seguir otro día)

Requisitos:  pip install streamlit pandas requests
Uso:         streamlit run editor_m3u.py
             (m3u_tester.py debe estar en la misma carpeta)
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from types import SimpleNamespace

import pandas as pd
import streamlit as st

import conexiones as cx
import epg_tools as epg
from m3u_tester import (ATTR_RE, UA_DEFECTO, UAS_PRESET, Canal, cargar_lista,
                        descargar_xtream, parsear_m3u, probar_canal)

from pathlib import Path

APP_NOMBRE = "MARDAMAX EDITOR M3U"


def enlace_donacion() -> str:
    """Enlace de donación a PayPal. Se configura en el archivo «paypal.txt» (junto al editor)
    o en la variable de entorno MARDAMAX_PAYPAL. Vale tu correo de PayPal o un enlace
    completo (paypal.me/… o un botón de donación de PayPal)."""
    import os
    from urllib.parse import quote
    # 1) En el .exe: enlace compilado dentro del programa (no se puede ver ni cambiar)
    try:
        import donacion_cfg  # lo genera crear_exe.bat a partir de paypal.txt
        valor = (donacion_cfg.ENLACE or "").strip()
    except Exception:  # noqa: BLE001
        valor = ""
    # 2) En tu PC de trabajo: variable de entorno o paypal.txt
    if not valor:
        valor = os.environ.get("MARDAMAX_PAYPAL", "").strip()
    archivo = Path(__file__).with_name("paypal.txt")
    if not valor and archivo.exists():
        lineas = [l.strip() for l in archivo.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
        valor = lineas[0] if lineas else ""
    if not valor:
        return ""
    if valor.lower().startswith(("http://", "https://")):
        return valor
    return ("https://www.paypal.com/donate/?business=" + quote(valor) +
            "&currency_code=EUR&item_name=" + quote("Apoyo a MARDAMAX EDITOR M3U"))


PAYPAL_DONAR = enlace_donacion()
LOGO = Path(__file__).with_name("logo_mardamax.png")
st.set_page_config(page_title=APP_NOMBRE, layout="wide",
                   page_icon=str(LOGO) if LOGO.exists() else "📺")
if LOGO.exists():
    st.logo(str(LOGO), size="large")
SS = st.session_state
st.markdown("""<style>
.block-container {padding-top: 3.2rem; padding-left: 1.5rem; padding-right: 1.5rem;
                  max-width: 100%;}
section[data-testid="stSidebar"] {width: 280px !important;}
.mdx-marca {font-weight: 800; font-size: 1.15rem; letter-spacing: .04em;
            background: linear-gradient(90deg, #5B1FD6, #B03CF5);
            -webkit-background-clip: text; -webkit-text-fill-color: transparent;
            margin-bottom: .4rem;}
.mdx-cab {display: flex; align-items: center; gap: .8rem; margin-bottom: .4rem;}
.mdx-cab img {width: 46px; height: 46px; border-radius: 10px;}
.mdx-cab h1 {font-size: 1.7rem; margin: 0; padding: 0; font-weight: 800;
             background: linear-gradient(90deg, #5B1FD6, #B03CF5);
             -webkit-background-clip: text; -webkit-text-fill-color: transparent;}
.mdx-pag {text-align: center; padding-top: .45rem;}
</style>""", unsafe_allow_html=True)
MAX_FILAS = 1500
SIN_GRUPO = "Sin grupo"
PIXEL_VACIO = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4"
               "2mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=")  # imagen transparente para "sin logo"
COLS_RES = ["calidad", "nota", "velocidad", "ratio", "tipo", "error"]


FILAS_PAGINA = 50


def paginar(items: list, clave: str, firma: str = "") -> list:
    """Muestra controles de página y devuelve solo los elementos de la página actual.
    `firma` cambia cuando cambian los filtros, para volver a la página 1."""
    total = len(items)
    paginas = max(1, -(-total // FILAS_PAGINA))
    kp, kf = f"pag_{clave}", f"pagfirma_{clave}"
    if SS.get(kf) != firma:
        SS[kf], SS[kp] = firma, 1
    SS[kp] = min(max(int(SS.get(kp, 1)), 1), paginas)

    def ir(n):
        SS[kp] = min(max(n, 1), paginas)

    if paginas > 1:
        c = st.columns([0.6, 0.6, 2.2, 1, 0.6, 0.6])
        c[0].button("⏮", key=f"{kp}_a", on_click=ir, args=(1,), disabled=SS[kp] <= 1,
                    width="stretch")
        c[1].button("◀", key=f"{kp}_b", on_click=ir, args=(SS[kp] - 1,),
                    disabled=SS[kp] <= 1, width="stretch")
        ini = (SS[kp] - 1) * FILAS_PAGINA
        c[2].markdown(f"<div class='mdx-pag'>Página <b>{SS[kp]}</b> de <b>{paginas}</b>"
                      f" · filas {ini + 1}-{min(ini + FILAS_PAGINA, total)} de {total}</div>",
                      unsafe_allow_html=True)
        c[3].number_input("Ir a página", 1, paginas, key=kp, label_visibility="collapsed")
        c[4].button("▶", key=f"{kp}_c", on_click=ir, args=(SS[kp] + 1,),
                    disabled=SS[kp] >= paginas, width="stretch")
        c[5].button("⏭", key=f"{kp}_d", on_click=ir, args=(paginas,),
                    disabled=SS[kp] >= paginas, width="stretch")
    ini = (SS[kp] - 1) * FILAS_PAGINA
    return items[ini:ini + FILAS_PAGINA]


def alto(n: int, maximo: int = 35 * (FILAS_PAGINA + 1) + 3) -> int:
    """Altura de tabla para que se vean todas las filas (hasta un máximo)."""
    return min(35 * (n + 1) + 3, maximo)


# ----------------------------------------------------------------------------
# Estado
# ----------------------------------------------------------------------------
def construir_df(canales: list[Canal], inicio: int = 0) -> pd.DataFrame:
    return pd.DataFrame({
        "incluir": True,
        "grupo": [c.grupo for c in canales],
        "orden": [float(i) for i in range(len(canales))],
        "nombre": [c.nombre for c in canales],
        "calidad": "",
        "nota": float("nan"),
        "velocidad": float("nan"),
        "ratio": float("nan"),
        "tipo": "",
        "error": "",
        "grupo_orig": [c.grupo for c in canales],
        "tvg_id": [dict(ATTR_RE.findall(c.extinf)).get("tvg-id", "") for c in canales],
        "logo": [dict(ATTR_RE.findall(c.extinf)).get("tvg-logo", "") for c in canales],
        "sug_id": "",
        "sug_conf": float("nan"),
        "url": [c.url for c in canales],
    }, index=pd.RangeIndex(inicio, inicio + len(canales), name="id"))


def iniciar_estado(cabecera: str, canales: list[Canal]) -> None:
    SS.cabecera = cabecera
    SS.raw = {i: {"extinf": c.extinf, "extras": c.extras} for i, c in enumerate(canales)}
    df = construir_df(canales)
    SS.df = df
    SS.grupos = list(dict.fromkeys(df["grupo"]))
    SS.ver = 0
    SS.pop("epg", None)
    SS.epg_fuentes = []
    SS.marcados = set()


def fusionar(canales: list[Canal], evitar_dup: bool, prefijo: str) -> tuple[int, int]:
    """Añade canales a la lista actual. Devuelve (añadidos, repetidos saltados)."""
    df = SS.df
    vistos = set(df["url"]) if evitar_dup else set()
    nuevos = []
    for c in canales:
        if evitar_dup and c.url in vistos:
            continue
        vistos.add(c.url)
        nuevos.append(c)
    if not nuevos:
        return 0, len(canales)
    inicio = int(df.index.max()) + 1 if len(df) else 0
    extra = construir_df(nuevos, inicio)
    if prefijo:
        extra["grupo"] = prefijo + extra["grupo"]
    for i, c in zip(extra.index, nuevos):
        SS.raw[i] = {"extinf": c.extinf, "extras": c.extras}
    SS.df = pd.concat([df, extra])
    for g in dict.fromkeys(extra["grupo"]):
        if g not in SS.grupos:
            SS.grupos.append(g)
    SS.ver += 1
    return len(nuevos), len(canales) - len(nuevos)


def _host(url: str) -> str:
    return re.sub(r"^https?://", "", url.strip()).split("/")[0].split("?")[0]


def _rellenar_xtream() -> None:
    c = cx.de_tipo("xtream").get(SS.get("xt_sel"))
    if c:
        SS.xt_srv, SS.xt_user = c["servidor"], c["usuario"]
        SS.xt_pass, SS.xt_fmt = cx.descifrar(c["clave"]), c.get("formato", "ts")
        SS.xt_nombre = SS.xt_sel
    else:
        SS.xt_srv = SS.xt_user = SS.xt_pass = SS.xt_nombre = ""


def _olvidar_xtream() -> None:
    cx.borrar(SS.get("xt_sel", ""))
    SS.xt_sel = "(nueva)"
    _rellenar_xtream()


def _rellenar_url() -> None:
    c = cx.de_tipo("url").get(SS.get("url_sel"))
    SS.url_txt = cx.descifrar(c["url"]) if c else ""
    SS.url_nombre = SS.url_sel if c else ""


def _olvidar_url() -> None:
    cx.borrar(SS.get("url_sel", ""))
    SS.url_sel = "(nueva)"
    _rellenar_url()


def coincide_textos(serie: pd.Series, textos: list[str], mayus: bool,
                    palabra: bool) -> pd.Series:
    """True donde el texto contiene alguno de `textos`."""
    if not textos:
        return pd.Series(False, index=serie.index)
    partes = [rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])" if palabra else re.escape(t)
              for t in textos]
    return serie.astype(str).str.contains("|".join(partes), regex=True, na=False,
                                          flags=0 if mayus else re.IGNORECASE)


def seccion_limpieza(pref: str, ambito_defecto: str) -> None:
    """Eliminar todo excepto (o solo) lo que contenga ciertos textos."""
    df = SS.df
    lim = SS.get(f"{pref}_pend")
    with st.expander("🧹 Limpieza por texto: eliminar todo excepto lo que contenga…",
                     expanded=bool(lim)):
        st.caption("Escribe los textos que quieres conservar, separados por comas, p. ej. "
                   "`|ES|, ES -, ESPAÑA`. Se elimina todo canal o grupo que no contenga "
                   "ninguno de ellos.")
        t1, t2 = st.columns([3, 2])
        textos_l = [t.strip() for t in t1.text_input("Textos a conservar", key=f"{pref}_textos",
                                                     placeholder="|ES|, ES -, ESPAÑA")
                    .split(",") if t.strip()]
        modo_l = t2.radio("Qué hacer",
                          ["Eliminar todo EXCEPTO lo que contenga estos textos",
                           "Eliminar SOLO lo que contenga estos textos"], key=f"{pref}_modo")
        t3, t4, t5 = st.columns([2, 1.5, 1.5])
        opciones_amb = ["Nombre del grupo", "Nombre del canal", "Grupo o canal"]
        ambito = t3.radio("Buscar en", opciones_amb, key=f"{pref}_ambito", horizontal=True,
                          index=opciones_amb.index(ambito_defecto))
        mayus = t4.checkbox("Distinguir mayúsculas", value=True, key=f"{pref}_mayus",
                            help="Recomendado: así «ES» no coincide con «series»")
        palabra = t5.checkbox("Palabra completa", value=False, key=f"{pref}_palabra",
                              help="«ES» coincide con «|ES|» o «ES -», pero no con «BEST»")
        accion_l = st.radio("Los que se quitan…",
                            ["Se eliminan de la lista", "Solo se excluyen (recuperables)"],
                            key=f"{pref}_accion", horizontal=True)

        if textos_l:
            c_grupo = coincide_textos(df["grupo"], textos_l, mayus, palabra)
            c_canal = coincide_textos(df["nombre"], textos_l, mayus, palabra)
            coinc = (c_grupo if ambito == "Nombre del grupo" else
                     c_canal if ambito == "Nombre del canal" else c_grupo | c_canal)
            quitar_m = ~coinc if modo_l.startswith("Eliminar todo") else coinc
            ids_quitar = df.index[quitar_m].tolist()
            grupos_afect = df.loc[quitar_m, "grupo"].value_counts()
            vacios = [g for g in grupos_afect.index
                      if grupos_afect[g] == int((df["grupo"] == g).sum())]
            # grupos sin canales que tampoco cumplen (solo cuenta el nombre del grupo)
            if ambito != "Nombre del canal":
                sin_canales = [g for g in SS.grupos if g not in set(df["grupo"])]
                cg = coincide_textos(pd.Series(sin_canales, dtype=str), textos_l, mayus,
                                     palabra)
                vacios += [g for g, ok in zip(sin_canales, cg)
                           if (not ok if modo_l.startswith("Eliminar todo") else ok)]
            r1, r2, r3 = st.columns(3)
            r1.metric("Canales que se quedan", len(df) - len(ids_quitar))
            r2.metric("Canales que se quitan", len(ids_quitar))
            r3.metric("Grupos que desaparecen", len(vacios))
            if len(grupos_afect):
                with st.container(height=220):
                    st.dataframe(
                        pd.DataFrame({"Grupo": grupos_afect.index,
                                      "Canales que se quitan": grupos_afect.values,
                                      "De": [int((df["grupo"] == g).sum())
                                             for g in grupos_afect.index]}),
                        hide_index=True, width="stretch")
            if st.button(f"🧹 Aplicar ({len(ids_quitar)} canales)", type="primary",
                         key=f"{pref}_aplicar",
                         disabled=not ids_quitar and not vacios):
                SS[f"{pref}_pend"] = {"ids": ids_quitar, "vacios": vacios,
                                    "eliminar": accion_l.startswith("Se eliminan")}
                st.rerun()

        if lim:
            ids_l = [i for i in lim["ids"] if i in df.index]
            verbo = "eliminar" if lim["eliminar"] else "excluir"
            st.warning(f"¿Seguro que quieres **{verbo} {len(ids_l)} canales**"
                       + (f" y quitar **{len(lim['vacios'])} grupos**" if lim["vacios"]
                          else "") + "?"
                       + ("  \nEliminar no se puede deshacer (salvo recargando la lista "
                          "o un proyecto guardado)." if lim["eliminar"] else ""))
            k1, k2, _ = st.columns([1.3, 1, 3])
            if k1.button(f"Sí, {verbo}", type="primary", width="stretch", key=f"{pref}_ok"):
                if lim["eliminar"]:
                    df.drop(index=ids_l, inplace=True)
                    for i in ids_l:
                        SS.raw.pop(i, None)
                    SS.get("marcados", set()).difference_update(ids_l)
                    quitar_g = set(lim["vacios"])
                    SS.grupos = [g for g in SS.grupos if g not in quitar_g]
                else:
                    df.loc[ids_l, "incluir"] = False
                SS.pop(f"{pref}_pend", None)
                SS.aviso = (f"🧹 {len(ids_l)} canales "
                            + ("eliminados" if lim["eliminar"] else "excluidos")
                            + (f", {len(lim['vacios'])} grupos quitados"
                               if lim["eliminar"] and lim["vacios"] else ""))
                refrescar()
            if k2.button("Cancelar", width="stretch", key=f"{pref}_no"):
                SS.pop(f"{pref}_pend", None)
                st.rerun()


def sincronizar_grupos() -> None:
    for g in SS.df["grupo"].unique():
        if g not in SS.grupos:
            SS.grupos.append(g)


def refrescar() -> None:
    SS.ver += 1  # fuerza a los editores a recargar datos
    st.rerun()


def ids_de_grupo(g: str) -> list[int]:
    df = SS.df
    return df[df["grupo"] == g].sort_values("orden", kind="stable").index.tolist()


def renumerar(ids: list[int]) -> None:
    SS.df.loc[ids, "orden"] = [float(k) for k in range(len(ids))]


def mover(ids, destino: str) -> None:
    df = SS.df
    ids = [i for i in ids if df.at[i, "grupo"] != destino]
    if destino not in SS.grupos:
        SS.grupos.append(destino)
    if not ids:
        return
    base = df.loc[df["grupo"] == destino, "orden"].max()
    base = -1.0 if pd.isna(base) else base
    df.loc[ids, "grupo"] = destino
    df.loc[ids, "orden"] = [base + 1 + k for k in range(len(ids))]


def copiar(ids, destino: str) -> int:
    """Duplica los canales en otro grupo (el original se queda donde estaba)."""
    df = SS.df
    if destino not in SS.grupos:
        SS.grupos.append(destino)
    ya = set(df.loc[df["grupo"] == destino, "url"])
    ids = [i for i in ids if df.at[i, "url"] not in ya]  # evita duplicados en el destino
    if not ids:
        return 0
    base = df.loc[df["grupo"] == destino, "orden"].max()
    base = -1.0 if pd.isna(base) else base
    nuevo_id = int(df.index.max()) + 1
    nuevas = df.loc[ids].copy()
    nuevas.index = pd.Index(range(nuevo_id, nuevo_id + len(ids)), name=df.index.name)
    nuevas["grupo"] = destino
    nuevas["orden"] = [base + 1 + k for k in range(len(ids))]
    for viejo, nuevo in zip(ids, nuevas.index):
        SS.raw[nuevo] = dict(SS.raw[viejo])
    SS.df = pd.concat([df, nuevas])
    return len(ids)


def probar(ids) -> None:
    ids = list(ids)
    if not ids:
        st.warning("No hay canales que probar.")
        return
    cfg = SimpleNamespace(ua=SS.ua, timeout=SS.timeout, duracion=SS.duracion,
                          segmentos=3, variante="max", reintentos=1, ffprobe=False,
                          pausa=SS.pausa)
    df = SS.df
    barra = st.progress(0.0, text="Probando…")
    with ThreadPoolExecutor(max_workers=SS.hilos) as pool:
        futs = {pool.submit(probar_canal,
                            Canal(df.at[i, "nombre"], df.at[i, "grupo"],
                                  df.at[i, "url"], SS.raw[i]["extinf"],
                                  SS.raw[i]["extras"]), cfg): i
                for i in ids}
        for n, f in enumerate(as_completed(futs), 1):
            i, c = futs[f], f.result()
            df.loc[i, COLS_RES] = [c.calidad, c.nota, c.velocidad_mbps,
                                   c.ratio, c.tipo, c.error]
            barra.progress(n / len(futs),
                           text=f"{n}/{len(futs)} · {c.nombre[:40]} → {c.calidad}")


# ----------------------------------------------------------------------------
# Exportación
# ----------------------------------------------------------------------------
def partir_extinf(ext: str) -> tuple[str, str]:
    """Separa '#EXTINF:-1 attrs="..."' del nombre (primera coma fuera de comillas)."""
    dentro = False
    for k, ch in enumerate(ext):
        if ch == '"':
            dentro = not dentro
        elif ch == "," and not dentro:
            return ext[:k], ext[k + 1:]
    return ext, ""


def construir_entrada(i: int, fila, marcar: bool) -> str:
    prefijo, _ = partir_extinf(SS.raw[i]["extinf"])
    grupo = str(fila.grupo).replace('"', "'")
    if 'group-title="' in prefijo:
        prefijo = re.sub(r'group-title="[^"]*"', lambda _: f'group-title="{grupo}"',
                         prefijo, count=1)
    else:
        prefijo += f' group-title="{grupo}"'
    for attr, col in (("tvg-id", "tvg_id"), ("tvg-logo", "logo")):
        valor = str(getattr(fila, col, "") or "").replace('"', "'").strip()
        if f'{attr}="' in prefijo:
            prefijo = re.sub(rf'(?<![\w-]){attr}="[^"]*"', lambda _: f'{attr}="{valor}"',
                             prefijo, count=1)
        elif valor:
            prefijo = re.sub(r"^(#EXTINF:\s*-?[\d.]+)", lambda m: f'{m.group(1)} {attr}="{valor}"',
                             prefijo, count=1)
    nombre = fila.nombre
    if marcar and fila.calidad:
        nombre += f" [{fila.calidad} {'' if pd.isna(fila.nota) else int(fila.nota)}]".replace(" ]", "]")
    extras = [f"#EXTGRP:{grupo}" if e.startswith("#EXTGRP:") else e
              for e in SS.raw[i]["extras"]]
    return "\n".join([f"{prefijo},{nombre}", *extras, fila.url])


def canales_exportables(sin_caidos: bool, nota_min: int, solo_probados: bool) -> pd.DataFrame:
    df = SS.df[SS.df["incluir"]].copy()
    if sin_caidos:
        df = df[df["calidad"] != "Caído"]
    if solo_probados:
        df = df[df["calidad"] != ""]
    if nota_min > 0:
        df = df[df["nota"].isna() | (df["nota"] >= nota_min)]
    pos = {g: k for k, g in enumerate(SS.grupos)}
    df["_g"] = df["grupo"].map(pos).fillna(len(pos))
    return df.sort_values(["_g", "orden"], kind="stable")


def cabecera_salida(con_epg: bool) -> str:
    cab = SS.cabecera
    fuentes = [u for u in SS.get("epg_fuentes", []) if u.startswith("http")]
    if con_epg and fuentes:
        valor = ",".join(fuentes)
        cab = re.sub(r'\s(url-tvg|x-tvg-url)="[^"]*"', "", cab)
        cab = f'{cab} url-tvg="{valor}" x-tvg-url="{valor}"'
    return cab


def generar_m3u(df: pd.DataFrame, marcar: bool, con_epg: bool = True) -> str:
    partes = [cabecera_salida(con_epg)] + [construir_entrada(i, f, marcar)
                                           for i, f in df.iterrows()]
    return "\n".join(partes) + "\n"


def ocultar(url: str) -> str:
    return re.sub(r"password=[^&]+", "password=***", url)


def epg_proveedor() -> str:
    """URL de la guía (xmltv.php) de la cuenta Xtream, si se puede deducir."""
    if SS.get("xtream"):
        srv, u, p = SS.xtream
    else:
        m = None
        for url in SS.df["url"]:
            m = re.match(r"(https?://[^/]+)/(?:live|movie|series)/([^/]+)/([^/]+)/", url)
            if m:
                break
        if not m:
            return ""
        srv, u, p = m.groups()
    if not srv.lower().startswith(("http://", "https://")):
        srv = "http://" + srv
    return f"{srv}/xmltv.php?username={u}&password={p}"


def proyecto_json() -> str:
    return json.dumps({
        "cabecera": SS.cabecera,
        "grupos": SS.grupos,
        "epg_fuentes": SS.get("epg_fuentes", []),
        "raw": {str(k): v for k, v in SS.raw.items()},
        "df": json.loads(SS.df.reset_index().to_json(orient="records")),
    }, ensure_ascii=False)


def cargar_proyecto(texto: str) -> None:
    d = json.loads(texto)
    SS.cabecera = d["cabecera"]
    SS.grupos = d["grupos"]
    SS.raw = {int(k): v for k, v in d["raw"].items()}
    df = pd.DataFrame(d["df"]).set_index("id")
    for col, defecto in (("tvg_id", None), ("logo", None), ("sug_id", ""),
                         ("sug_conf", float("nan"))):
        if col not in df:
            if defecto is None:  # proyectos antiguos: sacar del #EXTINF
                df[col] = [dict(ATTR_RE.findall(SS.raw[i]["extinf"])).get(
                    "tvg-id" if col == "tvg_id" else "tvg-logo", "") for i in df.index]
            else:
                df[col] = defecto
    for col in ("calidad", "tipo", "error", "tvg_id", "logo", "sug_id"):
        df[col] = df[col].fillna("")
    SS.df = df
    SS.ver = 0
    SS.epg_fuentes = d.get("epg_fuentes", [])
    SS.pop("epg", None)


# ----------------------------------------------------------------------------
# Barra lateral: carga y ajustes
# ----------------------------------------------------------------------------
with st.sidebar:
    st.markdown(f"<div class='mdx-marca'>{APP_NOMBRE}</div>", unsafe_allow_html=True)
    origen = st.radio("Cargar desde", ["Xtream", "Archivo", "URL", "Proyecto guardado"],
                      horizontal=True)
    ignorar_vod = st.checkbox("Ignorar películas y series (Xtream)", value=True,
                              help="Descarta URLs con /movie/ o /series/")
    hay_lista = "df" in SS
    if hay_lista and origen != "Proyecto guardado":
        modo_carga = st.radio("Con la lista que ya tienes abierta…",
                              ["Reemplazarla", "Fusionar (añadir a la actual)"],
                              key="modo_carga")
        if modo_carga.startswith("Fusionar"):
            st.checkbox("Saltar canales repetidos (misma URL)", value=True, key="fus_dup")
            st.text_input("Prefijo para los grupos de la lista nueva (opcional)",
                          key="fus_pref", placeholder="p. ej. «L2 · »")
    else:
        modo_carga = "Reemplazarla"

    texto, es_proyecto = None, False
    if origen == "Xtream":
        guardadas = cx.de_tipo("xtream")
        if "xt_sel" not in SS and guardadas:  # al abrir: rellena la primera guardada
            SS.xt_sel = next(iter(guardadas))
            _rellenar_xtream()
        st.selectbox("Conexión guardada", ["(nueva)"] + list(guardadas), key="xt_sel",
                     on_change=_rellenar_xtream)
        # En un formulario: lo escrito se envía al pulsar el botón (o Intro), aunque
        # no se haya salido del último campo.
        with st.form("form_xtream", border=False):
            servidor = st.text_input("Servidor", key="xt_srv",
                                     placeholder="http://servidor.com:8080")
            usuario = st.text_input("Usuario", key="xt_user")
            clave = st.text_input("Contraseña", type="password", key="xt_pass")
            formato = st.radio("Formato de los canales", ["ts", "m3u8"], horizontal=True,
                               key="xt_fmt")
            recordar = st.checkbox("Recordar esta conexión", value=True, key="xt_rec",
                                   help="Se guarda en este PC; la contraseña va cifrada con "
                                        "tu usuario de Windows")
            st.text_input("Nombre de la conexión (si la recuerdas)", key="xt_nombre",
                          placeholder=_host(servidor) or "p. ej. Plaza")
            pulsado = st.form_submit_button("Generar lista", type="primary",
                                            width="stretch")
        if SS.get("xt_sel", "(nueva)") != "(nueva)":
            st.button("🗑️ Olvidar esta conexión", on_click=_olvidar_xtream,
                      help="Borra la conexión guardada seleccionada")
        faltan = [n for n, v in (("servidor", servidor), ("usuario", usuario),
                                 ("contraseña", clave)) if not (v or "").strip()]
        generar = pulsado and not faltan
        if pulsado and faltan:
            st.warning("Falta rellenar: " + ", ".join(faltan))
        if generar:
            try:
                with st.spinner("Pidiendo la lista al servidor…"):
                    SS.xtream_pend = (servidor.strip().rstrip("/"), usuario, clave)
                    texto = descargar_xtream(servidor, usuario, clave,
                                             SS.get("ua", UA_DEFECTO),
                                             incluir_vod=not ignorar_vod, formato=formato)
                if recordar:
                    nombre_c = (SS.get("xt_nombre") or "").strip() or _host(servidor)
                    cx.guardar_xtream(nombre_c, servidor.strip(), usuario, clave, formato)
                    SS.aviso_con = f"🔐 Conexión «{nombre_c}» guardada"
            except Exception as e:  # noqa: BLE001
                st.error(f"No se pudo generar: {e}")
    elif origen == "Archivo":
        f = st.file_uploader("Lista .m3u / .m3u8", type=["m3u", "m3u8", "txt"])
        if f and st.button("Cargar lista", type="primary"):
            texto = f.getvalue().decode("utf-8", errors="replace")
    elif origen == "URL":
        guardadas = cx.de_tipo("url")
        if "url_sel" not in SS and guardadas:
            SS.url_sel = next(iter(guardadas))
            _rellenar_url()
        st.selectbox("Lista guardada", ["(nueva)"] + list(guardadas), key="url_sel",
                     on_change=_rellenar_url)
        with st.form("form_url", border=False):
            url = st.text_input("URL de la lista", type="password", key="url_txt",
                                help="Se oculta porque suele llevar usuario y contraseña")
            recordar_u = st.checkbox("Recordar esta URL", value=True, key="url_rec")
            st.text_input("Nombre (si la recuerdas)", key="url_nombre",
                          placeholder=_host(url) or "Mi lista")
            pulsado_u = st.form_submit_button("Descargar lista", type="primary",
                                              width="stretch")
        if SS.get("url_sel", "(nueva)") != "(nueva)":
            st.button("🗑️ Olvidar esta lista", on_click=_olvidar_url, key="olv_url")
        descargar_b = pulsado_u and bool((url or "").strip())
        if pulsado_u and not descargar_b:
            st.warning("Escribe primero la URL de la lista")
        if descargar_b:
            try:
                with st.spinner("Descargando…"):
                    texto = cargar_lista(url.strip(), SS.get("ua", UA_DEFECTO), 10)
                if recordar_u:
                    nombre_c = (SS.get("url_nombre") or "").strip() or _host(url)
                    cx.guardar_url(nombre_c, url.strip())
                    SS.aviso_con = f"🔐 Lista «{nombre_c}» guardada"
            except Exception as e:  # noqa: BLE001
                st.error(f"No se pudo descargar: {e}")
    else:
        f = st.file_uploader("Proyecto .json", type=["json"])
        if f and st.button("Abrir proyecto", type="primary"):
            texto, es_proyecto = f.getvalue().decode("utf-8"), True

    if texto:
        if es_proyecto:
            cargar_proyecto(texto)
        else:
            cab, canales = parsear_m3u(texto)
            if ignorar_vod:
                canales = [c for c in canales
                           if "/movie/" not in c.url and "/series/" not in c.url]
            pend = SS.pop("xtream_pend", None) if origen == "Xtream" else None
            if modo_carga.startswith("Fusionar"):
                n, rep_ = fusionar(canales, SS.get("fus_dup", True),
                                   SS.get("fus_pref", ""))
                SS.aviso = (f"🔗 Fusionadas: {n} canales añadidos"
                            + (f", {rep_} repetidos saltados" if rep_ else ""))
                if not SS.get("xtream") and pend:
                    SS.xtream = pend
            else:
                iniciar_estado(cab, canales)
                SS.xtream = pend
        if SS.get("aviso_con"):
            SS.aviso = (SS.get("aviso", "") + "  ·  " if SS.get("aviso") else "") + \
                SS.pop("aviso_con")
        st.rerun()

    st.divider()
    st.subheader("Ajustes de prueba")
    st.number_input("Conexiones simultáneas", 1, 10, 1, key="hilos",
                    help="La mayoría de proveedores solo permiten 1-2")
    st.number_input("Segundos de lectura (TS)", 2, 20, 6, key="duracion")
    st.number_input("Timeout (s)", 3, 30, 8, key="timeout")
    st.number_input("Pausa entre canales (s)", 0.0, 10.0, 2.0, 0.5, key="pausa",
                    help="Da tiempo al servidor a liberar la conexión anterior "
                         "(evita falsos «caídos» por límite de conexiones)")
    preset = st.selectbox("Identificarse como", list(UAS_PRESET) + ["Personalizado"],
                          help="Algunos servidores solo aceptan ciertas apps (403 Forbidden)")
    if preset == "Personalizado":
        st.text_input("User-Agent", UA_DEFECTO, key="ua")
    else:
        SS.ua = UAS_PRESET[preset]

    st.divider()
    if PAYPAL_DONAR:
        st.link_button("💜 Apoya el proyecto · Donar con PayPal", PAYPAL_DONAR, width="stretch",
                       help="Abre PayPal para hacer una donación")
    else:
        st.caption("💜 Botón de donación: escribe tu correo de PayPal en «paypal.txt» "
                   "junto al editor para activarlo.")
    if "df" in SS:
        st.divider()
        df = SS.df
        c1, c2 = st.columns(2)
        c1.metric("Canales", len(df))
        c2.metric("Incluidos", int(df["incluir"].sum()))
        c1.metric("Grupos", len(SS.grupos))
        c2.metric("Probados", int((df["calidad"] != "").sum()))

def cabecera_app() -> None:
    import base64
    img = (f"<img src='data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}'>"
           if LOGO.exists() else "📺")
    st.markdown(f"<div class='mdx-cab'>{img}<h1>{APP_NOMBRE}</h1></div>",
                unsafe_allow_html=True)


cabecera_app()
if "df" not in SS:
    st.info("Carga una lista desde la barra lateral para empezar: cuenta Xtream, "
            "archivo .m3u, URL o un proyecto guardado.")
    st.stop()

sincronizar_grupos()
if SS.get("aviso"):
    st.toast(SS.pop("aviso"))
df = SS.df
tab_can, tab_grp, tab_ord, tab_agr, tab_epg, tab_exp = st.tabs(
    ["📋 Canales", "🗂️ Grupos", "↕️ Ordenar", "🧩 Agrupar", "📡 EPG y logos", "💾 Exportar"])

# ----------------------------------------------------------------------------
# Pestaña Canales
# ----------------------------------------------------------------------------
with tab_can:
    f1, f2, f3, f4 = st.columns([2, 2, 1.3, 1])
    g_filtro = f1.selectbox("Grupo", ["(Todos)"] + SS.grupos)
    buscar = f2.text_input("Buscar canal", placeholder="p. ej. dazn, 1080, movistar…")
    estado = f3.selectbox("Estado", ["Todos", "Sin probar", "Funcionan", "Caídos"])
    solo_inc = f4.checkbox("Solo incluidos")

    m = pd.Series(True, index=df.index)
    if g_filtro != "(Todos)":
        m &= df["grupo"] == g_filtro
    if buscar:
        m &= df["nombre"].str.contains(buscar, case=False, regex=False)
    if estado == "Sin probar":
        m &= df["calidad"] == ""
    elif estado == "Funcionan":
        m &= ~df["calidad"].isin(["", "Caído"])
    elif estado == "Caídos":
        m &= df["calidad"] == "Caído"
    if solo_inc:
        m &= df["incluir"]

    seccion_limpieza("lc", "Nombre del canal")

    marcados: set = SS.setdefault("marcados", set())
    marcados &= set(df.index)  # limpia ids que ya no existen

    # Confirmación de borrado pendiente
    pend = [i for i in SS.get("borrar_pend", []) if i in df.index]
    if pend:
        nombres = ", ".join(df.loc[pend[:5], "nombre"]) + (" …" if len(pend) > 5 else "")
        st.warning(f"🗑️ Vas a **eliminar {len(pend)} canal(es)** de la lista: {nombres}  \n"
                   "No se puede deshacer (salvo que recargues la lista o un proyecto guardado).")
        k1, k2, _ = st.columns([1.4, 1, 3])
        if k1.button(f"Sí, eliminar {len(pend)}", type="primary", width="stretch"):
            df.drop(index=pend, inplace=True)
            for i in pend:
                SS.raw.pop(i, None)
            marcados.difference_update(pend)
            SS.pop("borrar_pend", None)
            SS.aviso = f"🗑️ {len(pend)} canal(es) eliminados"
            refrescar()
        if k2.button("Cancelar", width="stretch"):
            SS.pop("borrar_pend", None)
            refrescar()

    orden_vista = df[m].sort_values(["grupo", "orden"], kind="stable").index.tolist()
    total_filtro = len(orden_vista)

    # --- Barra de selección (vale para todas las páginas) ---
    s0, s1, s2, s3, s4 = st.columns([1.6, 1.5, 1.5, 1.2, 1.1])
    s0.markdown(f"<div class='mdx-pag'>✔ <b>{len(marcados)}</b> marcados "
                f"de {len(df)} canales</div>", unsafe_allow_html=True)
    if s1.button(f"✔ Marcar TODA la lista ({len(df)})", width="stretch"):
        marcados.update(df.index)
        refrescar()
    if s2.button(f"✔ Marcar los filtrados ({total_filtro})", width="stretch",
                 disabled=total_filtro == len(df)):
        marcados.update(orden_vista)
        refrescar()
    pagina = paginar(orden_vista, "canales", f"{g_filtro}|{buscar}|{estado}|{solo_inc}")
    if s3.button("✔ Marcar página", width="stretch"):
        marcados.update(pagina)
        refrescar()
    if s4.button("✖ Desmarcar", width="stretch", disabled=not marcados):
        marcados.clear()
        refrescar()

    vista = df.loc[pagina].copy()
    vista.insert(0, "sel", pd.Series([i in marcados for i in pagina], index=vista.index,
                                     dtype=bool))
    vista["incluir"] = vista["incluir"].astype(bool)
    vista["ver"] = vista["logo"].where(vista["logo"].ne(""), PIXEL_VACIO)

    clave_ed = f"ed_can_{SS.ver}_{hash(tuple(pagina))}"

    def _sync_canales(clave=clave_ed, ids=tuple(pagina)) -> None:
        """Guarda al momento lo editado en la tabla (casillas incluidas)."""
        for pos, cambios in SS.get(clave, {}).get("edited_rows", {}).items():
            i = ids[int(pos)]
            for col, val in cambios.items():
                if col == "sel":
                    (SS.marcados.add if val else SS.marcados.discard)(i)
                elif col in ("incluir", "nombre", "grupo"):
                    SS.df.at[i, col] = val
                elif col in ("tvg_id", "logo"):
                    SS.df.at[i, col] = str(val or "").strip()

    st.data_editor(
        vista[["sel", "incluir", "ver", "nombre", "grupo", "grupo_orig", "url",
               "tvg_id", "logo", "calidad", "nota", "velocidad", "tipo", "error"]],
        key=clave_ed, on_change=_sync_canales,
        hide_index=True, width="stretch", height=alto(len(vista)),
        column_config={
            "sel": st.column_config.CheckboxColumn("✔", width=40),
            "incluir": st.column_config.CheckboxColumn("Inc.", width=45),
            "ver": st.column_config.ImageColumn("Logo", width=50),
            "nombre": st.column_config.TextColumn("Canal", width=200),
            "grupo": st.column_config.SelectboxColumn("Grupo", options=SS.grupos,
                                                      width=130),
            "grupo_orig": st.column_config.TextColumn("Grupo original", width=110),
            "url": st.column_config.TextColumn("URL", width=90),
            "tvg_id": st.column_config.TextColumn("EPG (tvg-id)", width=110),
            "logo": st.column_config.TextColumn("URL del logo", width=90),
            "calidad": st.column_config.TextColumn("Calidad", width=80),
            "nota": st.column_config.ProgressColumn("Nota", min_value=0,
                                                    max_value=100, format="%d",
                                                    width=80),
            "velocidad": st.column_config.NumberColumn("Mbps", format="%.1f",
                                                       width=60),
            "tipo": st.column_config.TextColumn("Tipo", width=65),
            "error": st.column_config.TextColumn("Error", width=120),
        },
        disabled=["ver", "grupo_orig", "url", "calidad", "nota", "velocidad", "tipo",
                  "error"],
    )
    st.caption("Los cambios de la tabla (casillas, nombre, grupo, EPG, logo) se guardan "
               "al momento. Las acciones de abajo se aplican a **todos los marcados**, "
               "estén en la página que estén.")

    a1, a2 = st.columns(2)
    destino = a1.selectbox("Mover / copiar a grupo", SS.grupos)
    nuevo = a2.text_input("…o a un grupo nuevo", placeholder="Nombre del grupo nuevo")
    b = st.columns(6)
    n_m = len(marcados)
    b_mover = b[0].button(f"➡️ Mover ({n_m})", disabled=not n_m, width="stretch")
    b_copiar = b[1].button(f"📄 Copiar ({n_m})", disabled=not n_m, width="stretch",
                           help="Añade una copia en el grupo destino; el original se "
                                "queda en su grupo")
    b_inc = b[2].button(f"✅ Incluir ({n_m})", disabled=not n_m, width="stretch")
    b_exc = b[3].button(f"🚫 Excluir ({n_m})", disabled=not n_m, width="stretch")
    b_probar = b[4].button(f"📶 Probar ({n_m})", disabled=not n_m, width="stretch")
    b_borrar = b[5].button(f"🗑️ Eliminar ({n_m})", disabled=not n_m, width="stretch",
                           help="Quita los canales de la lista (pide confirmación)")

    if b_mover or b_copiar or b_inc or b_exc or b_probar or b_borrar:
        objetivo = [i for i in df.sort_values(["grupo", "orden"], kind="stable").index
                    if i in marcados]
        destino_final = nuevo.strip() or destino
        if b_mover:
            mover(objetivo, destino_final)
            marcados.clear()
            SS.aviso = f"➡️ {len(objetivo)} canal(es) movidos a «{destino_final}»"
        elif b_copiar:
            n = copiar(objetivo, destino_final)
            marcados.clear()
            SS.aviso = f"📄 {n} canal(es) copiados a «{destino_final}»"
        elif b_inc:
            df.loc[objetivo, "incluir"] = True
        elif b_exc:
            df.loc[objetivo, "incluir"] = False
        elif b_borrar:
            SS.borrar_pend = objetivo
        elif b_probar:
            if len(objetivo) > 300:
                st.info(f"Probando {len(objetivo)} canales; puede tardar un rato.")
            probar(objetivo)
        refrescar()

# ----------------------------------------------------------------------------
# Pestaña Grupos
# ----------------------------------------------------------------------------
with tab_grp:
    seccion_limpieza("lg", "Nombre del grupo")

    st.caption("Cambia el nombre o la posición de los grupos (la posición es el orden "
               "en la lista final) y marca «Borrar» en los que quieras quitar.")
    c1, c2, c3 = st.columns([3, 1, 1])
    nombre_nuevo = c1.text_input("Crear grupo nuevo", key=f"nuevo_grp_{SS.ver}",
                                 placeholder="p. ej. ⭐ Favoritos")
    donde = c2.radio("Posición", ["Al principio", "Al final"], key="donde_grp")
    if c3.button("➕ Crear", width="stretch") and nombre_nuevo.strip():
        g = nombre_nuevo.strip()
        if g in SS.grupos:
            st.warning("Ese grupo ya existe.")
        else:
            SS.grupos.insert(0, g) if donde == "Al principio" else SS.grupos.append(g)
            refrescar()

    f1, f2, f3 = st.columns([3, 1.3, 2.2])
    filtro_g = f1.text_input("Filtrar grupos", key="filtro_grp",
                             placeholder="p. ej. UK, VOD, adultos… (vacío = todos)")
    marcar_todos = f2.checkbox("Marcar todos para borrar", key=f"marcar_todos_{SS.ver}",
                               help="Marca «Borrar» en todos los grupos que se ven "
                                    "(los filtrados)")
    modo_borrar = f3.radio("Al borrar un grupo, sus canales…",
                           ["Pasan a «Sin grupo» (excluidos)", "Se eliminan de la lista"],
                           key="modo_borrar")

    filas = []
    for pos, g in enumerate(SS.grupos, 1):
        if filtro_g and filtro_g.lower() not in g.lower():
            continue
        sub = df[df["grupo"] == g]
        ok = sub[~sub["calidad"].isin(["", "Caído"])]
        filas.append({"Posición": float(pos), "Grupo": g, "Canales": len(sub),
                      "Incluidos": int(sub["incluir"].sum()), "Funcionan": len(ok),
                      "Nota media": round(ok["nota"].mean()) if len(ok) else None,
                      "Borrar": bool(marcar_todos)})
    filtrados_g = [f["Grupo"] for f in filas]
    filas = paginar(filas, "grupos", filtro_g)
    tabla = pd.DataFrame(filas, index=[f["Grupo"] for f in filas],
                         columns=["Posición", "Grupo", "Canales", "Incluidos",
                                  "Funcionan", "Nota media", "Borrar"])
    tabla["Borrar"] = tabla["Borrar"].astype(bool)
    tabla["Posición"] = tabla["Posición"].astype(float)
    st.caption(f"{len(filtrados_g)} de {len(SS.grupos)} grupos"
               + (f" · {len(filtrados_g)} marcados para borrar"
                  if marcar_todos else ""))

    with st.form(f"form_grupos_{SS.ver}_{filtro_g}_{marcar_todos}"):
        ed_g = st.data_editor(
            tabla, hide_index=True, width="stretch", height=alto(len(tabla)),
            column_config={
                "Posición": st.column_config.NumberColumn(min_value=0, step=0.5,
                                                          help="Usa decimales para colocar "
                                                               "entre dos (p. ej. 2.5)"),
                "Grupo": st.column_config.TextColumn(width=300),
                "Nota media": st.column_config.ProgressColumn(min_value=0, max_value=100,
                                                              format="%d"),
                "Borrar": st.column_config.CheckboxColumn("🗑️ Borrar"),
            },
            disabled=["Canales", "Incluidos", "Funcionan", "Nota media"],
        )
        g1, g2, g3 = st.columns(3)
        gb_guardar = g1.form_submit_button("💾 Guardar grupos (y borrar marcados)",
                                           type="primary")
        gb_az = g2.form_submit_button("🔤 Ordenar A-Z")
        gb_vacios = g3.form_submit_button("🧹 Quitar grupos vacíos")

    if gb_guardar:
        # Los grupos ocultos por el filtro conservan su posición y su nombre
        cambios = {orig: fila for orig, fila in ed_g.iterrows()}
        entradas = []
        for pos, g in enumerate(SS.grupos, 1):
            fila = cambios.get(g)
            if fila is None and marcar_todos and g in filtrados_g:
                # grupos filtrados de otras páginas: también se borran
                fila = {"Posición": float(pos), "Grupo": g, "Borrar": True}
            entradas.append((float(fila["Posición"]) if fila is not None else float(pos),
                             g, fila))
        entradas.sort(key=lambda e: e[0])
        nuevos, borrados, eliminar = [], 0, modo_borrar.startswith("Se eliminan")
        for _, orig, fila in entradas:
            idx = df["grupo"] == orig
            if fila is not None and fila["Borrar"]:
                borrados += 1
                if eliminar:
                    quitar = df.index[idx]
                    df.drop(index=quitar, inplace=True)
                    for i in quitar:
                        SS.raw.pop(i, None)
                else:
                    df.loc[idx, "grupo"] = SIN_GRUPO
                    df.loc[idx, "incluir"] = False
                continue
            g = (str(fila["Grupo"]).strip() or orig) if fila is not None else orig
            if g != orig:
                df.loc[idx, "grupo"] = g
            if g not in nuevos:
                nuevos.append(g)
        if (df["grupo"] == SIN_GRUPO).any() and SIN_GRUPO not in nuevos:
            nuevos.append(SIN_GRUPO)
        SS.grupos = nuevos
        if borrados:
            SS.aviso = f"🗑️ {borrados} grupo(s) borrados"
        refrescar()
    if gb_az:
        SS.grupos = sorted(SS.grupos, key=str.lower)
        refrescar()
    if gb_vacios:
        usados = set(df["grupo"])
        SS.grupos = [g for g in SS.grupos if g in usados]
        refrescar()

# ----------------------------------------------------------------------------
# Pestaña Ordenar
# ----------------------------------------------------------------------------
with tab_ord:
    g_ord = st.selectbox("Grupo a ordenar", SS.grupos, key="g_ord")
    ids = ids_de_grupo(g_ord)
    if not ids:
        st.info("Este grupo está vacío. Mueve canales a él desde la pestaña Canales.")
    else:
        renumerar(ids)
        o1, o2 = st.columns([3, 4])
        sel_id = o1.selectbox("Canal", ids, format_func=lambda i: df.at[i, "nombre"],
                              key=f"sel_ord_{g_ord}")
        bs = o2.columns(4)
        pos = ids.index(sel_id)
        nuevo_orden = None
        if bs[0].button("⏫ Primero", width="stretch"):
            nuevo_orden = [sel_id] + ids[:pos] + ids[pos + 1:]
        if bs[1].button("⬆️ Subir", width="stretch") and pos > 0:
            nuevo_orden = ids.copy()
            nuevo_orden[pos - 1], nuevo_orden[pos] = nuevo_orden[pos], nuevo_orden[pos - 1]
        if bs[2].button("⬇️ Bajar", width="stretch") and pos < len(ids) - 1:
            nuevo_orden = ids.copy()
            nuevo_orden[pos + 1], nuevo_orden[pos] = nuevo_orden[pos], nuevo_orden[pos + 1]
        if bs[3].button("⏬ Último", width="stretch"):
            nuevo_orden = ids[:pos] + ids[pos + 1:] + [sel_id]
        if nuevo_orden:
            renumerar(nuevo_orden)
            refrescar()

        vista_o = df.loc[paginar(ids, "orden", g_ord),
                         ["orden", "nombre", "incluir", "calidad", "nota"]].copy()
        vista_o["orden"] += 1
        with st.form(f"form_orden_{SS.ver}_{g_ord}"):
            ed_o = st.data_editor(
                vista_o, hide_index=True, width="stretch", height=alto(len(vista_o)),
                column_config={
                    "orden": st.column_config.NumberColumn("Pos.", step=0.5,
                                                           help="Escribe 2.5 para colocarlo "
                                                                "entre el 2 y el 3"),
                    "nombre": st.column_config.TextColumn("Canal", width=350),
                    "incluir": "Incluir",
                    "calidad": "Calidad",
                    "nota": st.column_config.ProgressColumn("Nota", min_value=0,
                                                            max_value=100, format="%d"),
                },
                disabled=["calidad", "nota"],
            )
            p = st.columns(3)
            ob_guardar = p[0].form_submit_button("💾 Guardar orden", type="primary")
            ob_nota = p[1].form_submit_button("🏆 Ordenar por nota")
            ob_az = p[2].form_submit_button("🔤 Ordenar A-Z")

        if ob_guardar or ob_nota or ob_az:
            df.loc[ed_o.index, "nombre"] = ed_o["nombre"]
            df.loc[ed_o.index, "incluir"] = ed_o["incluir"]
            completo = df.loc[ids, ["orden", "nombre", "nota"]].copy()
            completo["orden"] += 1
            completo.loc[ed_o.index, "orden"] = ed_o["orden"]
            if ob_nota:
                orden = completo.sort_values("nota", ascending=False, na_position="last",
                                             kind="stable").index.tolist()
            elif ob_az:
                orden = completo.sort_values("nombre", key=lambda s: s.str.lower(),
                                             kind="stable").index.tolist()
            else:
                orden = completo.sort_values("orden", kind="stable").index.tolist()
            renumerar(orden)
            refrescar()

# ----------------------------------------------------------------------------
# Pestaña Agrupar (automático por nombre o por palabras clave)
# ----------------------------------------------------------------------------
with tab_agr:
    st.caption("Reúne en grupos los canales con nombre igual o parecido, estén en el grupo "
               "que estén (p. ej. «M+ LaLiga TV FHD», «M+ LaLiga TV HD» y «M+ LaLiga TV» "
               "→ grupo «M+ LaLiga TV»). Primero ves la propuesta y luego la aplicas.")
    modo_a = st.radio("Cómo agrupar",
                      ["Automático: canales con nombre igual o parecido",
                       "Por palabras clave que yo indique",
                       "Por idioma / país"], key="agr_modo", horizontal=True)
    o1, o2 = st.columns([3, 2])
    origen_a = o1.multiselect("Grupos de origen (vacío = todos)", SS.grupos, key="agr_origen")
    solo_inc_a = o2.checkbox("Solo canales incluidos", value=False, key="agr_inc")

    formatos_idioma = {"Código (ES)": "codigo", "Nombre (España)": "nombre",
                       "Nombre y código (España · ES)": "ambos"}
    if modo_a.startswith("Automático"):
        p1, p2 = st.columns(2)
        umbral_a = p1.slider("Parecido mínimo entre nombres (%)", 70, 100, 90, key="agr_umbral",
                             help="100 = nombre idéntico (ignorando país y FHD/HD/HEVC…). "
                                  "Bájalo para juntar nombres más distintos.")
        minimo_a = p2.number_input("Mínimo de canales para crear un grupo", 1, 20, 2,
                                   key="agr_min")
    elif modo_a.startswith("Por palabras"):
        reglas_txt = st.text_area(
            "Una línea por grupo:  Nombre del grupo: texto1, texto2…  (si no pones «:», "
            "el texto es también el nombre del grupo)",
            key="agr_reglas", height=130,
            placeholder="DAZN\nLaLiga: LaLiga, LALIGA\nCine: Cine, M+ Estrenos, AMC\n"
                        "Deportes Movistar: M+ Deportes, M+ Vamos")
        k1, k2 = st.columns(2)
        mayus_a = k1.checkbox("Distinguir mayúsculas", value=False, key="agr_mayus")
        primera_a = k2.checkbox("Cada canal solo en la primera regla que cumpla",
                                value=True, key="agr_primera",
                                help="Si lo desmarcas, un canal puede ir a varios grupos "
                                     "(solo con «Copiar»)")
    else:
        st.caption("Crea un grupo por cada idioma/país detectado en el nombre del canal "
                   "(«|ES| …», «… (ES)», «UK: …») o, si no lo tiene, en su grupo («ES - FUTBOL»).")
        sin_idioma_a = st.checkbox("Poner los canales sin idioma reconocido en «Sin idioma»",
                                   value=False, key="agr_sin_idioma",
                                   help="Si no lo marcas, esos canales se quedan donde están")

    # Opciones de idioma para los modos automático y por palabras clave
    if not modo_a.startswith("Por idioma"):
        i1, i2, i3 = st.columns([1.3, 1.5, 1.5])
        separar_idioma = i1.checkbox("No mezclar idiomas", value=True, key="agr_sep_idioma",
                                     help="Canales iguales en distinto idioma (|ES|, |UK|…) "
                                          "van a grupos distintos")
        idioma_en_nombre = i2.checkbox("Añadir el idioma al nombre del grupo", value=False,
                                       key="agr_idioma_nombre",
                                       help="p. ej. «ES · M+ LaLiga TV»")
        formato_idioma = formatos_idioma[i3.selectbox("Formato del idioma", list(formatos_idioma),
                                                      key="agr_formato_idioma",
                                                      disabled=not idioma_en_nombre)]
    else:
        separar_idioma, idioma_en_nombre = True, True
        formato_idioma = formatos_idioma[st.selectbox("Nombre de los grupos", list(formatos_idioma),
                                                      index=2, key="agr_formato_idioma2")]

    def etiqueta_idioma(cod: str) -> str:
        if not cod:
            return "Sin idioma"
        nombre_i = epg.IDIOMAS.get(cod, cod)
        return {"codigo": cod, "nombre": nombre_i, "ambos": f"{nombre_i} · {cod}"}[formato_idioma]

    if st.button("🔎 Calcular propuesta", type="primary"):
        base = df
        if origen_a:
            base = base[base["grupo"].isin(origen_a)]
        if solo_inc_a:
            base = base[base["incluir"]]
        idiomas_b = {i: epg.detectar_idioma(base.at[i, "nombre"],
                                            base.at[i, "grupo_orig"] or base.at[i, "grupo"])
                     for i in base.index}

        def nombre_final(nombre_g: str, ids: list) -> str:
            if not idioma_en_nombre:
                return nombre_g
            cods = {idiomas_b.get(i, "") for i in ids}
            return f"{etiqueta_idioma(cods.pop())} · {nombre_g}" if len(cods) == 1 else nombre_g

        propuesta = []
        if modo_a.startswith("Automático"):
            grupos_ids = (epg.agrupar_por_idioma_y_nombre(base["nombre"].to_dict(), idiomas_b, umbral_a)
                          if separar_idioma else epg.agrupar_similares(base["nombre"].to_dict(), umbral_a))
            for ids in grupos_ids:
                if len(ids) >= minimo_a:
                    propuesta.append({"grupo": nombre_final(
                        epg.nombre_de_grupo(base.loc[ids, "nombre"]), ids), "ids": ids})
            # Mismo nombre en distintos idiomas: distinguirlos para que no se junten al crear
            from collections import Counter
            repetidos = {n for n, k in Counter(p["grupo"] for p in propuesta).items() if k > 1}
            for p in propuesta:
                if p["grupo"] in repetidos and separar_idioma:
                    cods = {idiomas_b.get(i, "") for i in p["ids"]}
                    if len(cods) == 1:
                        p["grupo"] = f"{etiqueta_idioma(cods.pop())} · {p['grupo']}"
        elif modo_a.startswith("Por palabras"):
            asignados = set()
            for linea in reglas_txt.splitlines():
                if not linea.strip():
                    continue
                nombre_g, _, textos = linea.partition(":")
                textos_r = [t.strip() for t in (textos or nombre_g).split(",") if t.strip()]
                nombre_g = nombre_g.strip()
                coinc = coincide_textos(base["nombre"], textos_r, mayus_a, False)
                ids = [i for i in base.index[coinc]
                       if not (primera_a and i in asignados)]
                asignados.update(ids)
                if not ids:
                    continue
                if separar_idioma:
                    por_idioma = {}
                    for i in ids:
                        por_idioma.setdefault(idiomas_b.get(i, ""), []).append(i)
                    varios = len(por_idioma) > 1
                    for cod, sub in por_idioma.items():
                        n = nombre_final(nombre_g, sub)
                        if varios and n == nombre_g:   # distinguir aunque no se pida el idioma
                            n = f"{etiqueta_idioma(cod)} · {nombre_g}"
                        propuesta.append({"grupo": n, "ids": sub})
                else:
                    propuesta.append({"grupo": nombre_final(nombre_g, ids), "ids": ids})
        else:
            por_idioma = {}
            for i, cod in idiomas_b.items():
                if cod or sin_idioma_a:
                    por_idioma.setdefault(cod, []).append(i)
            for cod, ids in sorted(por_idioma.items(), key=lambda kv: -len(kv[1])):
                propuesta.append({"grupo": etiqueta_idioma(cod), "ids": ids})
        SS.agr_prop = propuesta
        SS.agr_ver = SS.get("agr_ver", 0) + 1
        st.rerun()

    prop = SS.get("agr_prop")
    if prop is not None:
        if not prop:
            st.info("No se ha encontrado ningún grupo con esos criterios.")
        else:
            n_can = sum(len(p["ids"]) for p in prop)
            st.success(f"Propuesta: **{len(prop)} grupos** con **{n_can} canales**. "
                       "Revisa los nombres y desmarca los que no quieras.")
            tabla_p = pd.DataFrame({
                "aplicar": True,
                "grupo": [p["grupo"] for p in prop],
                "n": [len(p["ids"]) for p in prop],
                "ejemplos": [" · ".join(df.loc[p["ids"][:4], "nombre"]) +
                             (" …" if len(p["ids"]) > 4 else "") for p in prop],
                "origen": [", ".join(sorted(set(df.loc[p["ids"], "grupo"])))[:80]
                           for p in prop],
            })
            ed_p = st.data_editor(
                tabla_p, key=f"agr_ed_{SS.get('agr_ver', 0)}", hide_index=True,
                width="stretch", height=min(35 * (len(tabla_p) + 1) + 3, 560),
                column_config={
                    "aplicar": st.column_config.CheckboxColumn("✔", width=40),
                    "grupo": st.column_config.TextColumn("Grupo nuevo (editable)", width=220),
                    "n": st.column_config.NumberColumn("Canales", width=70),
                    "ejemplos": st.column_config.TextColumn("Canales que entran", width=520),
                    "origen": st.column_config.TextColumn("Vienen de", width=220),
                },
                disabled=["n", "ejemplos", "origen"])

            q1, q2, q3, q4 = st.columns([1.6, 1.4, 1.4, 1.4])
            accion_a = q1.radio("Los canales…", ["Se mueven al grupo nuevo",
                                                 "Se copian (el original se queda)"],
                                key="agr_accion")
            prefijo_a = q2.text_input("Prefijo de los grupos", key="agr_pref",
                                      placeholder="p. ej. «⭐ »")
            principio_a = q3.checkbox("Poner los grupos nuevos al principio", value=False,
                                      key="agr_principio")
            vacios_a = q4.checkbox("Quitar grupos que queden vacíos", value=True,
                                   key="agr_vacios")
            elegidos = [(str(f["grupo"]).strip(), prop[k]["ids"])
                        for k, (_, f) in enumerate(ed_p.iterrows())
                        if f["aplicar"] and str(f["grupo"]).strip()]
            b1, b2, _ = st.columns([1.6, 1, 3])
            if b1.button(f"✅ Crear {len(elegidos)} grupos", type="primary",
                         disabled=not elegidos):
                copiar_a = accion_a.startswith("Se copian")
                creados = []
                for nombre_g, ids in elegidos:
                    g = f"{prefijo_a}{nombre_g}"
                    ids = [i for i in ids if i in SS.df.index]
                    # dentro del grupo: mejor nota primero, luego por nombre
                    ids = sorted(ids, key=lambda i: (-(SS.df.at[i, "nota"]
                                                      if not pd.isna(SS.df.at[i, "nota"])
                                                      else -1), SS.df.at[i, "nombre"].lower()))
                    if copiar_a:
                        copiar(ids, g)
                    else:
                        mover(ids, g)
                    if g not in creados:
                        creados.append(g)
                if principio_a:
                    SS.grupos = creados + [g for g in SS.grupos if g not in creados]
                if vacios_a and not copiar_a:
                    usados = set(SS.df["grupo"])
                    SS.grupos = [g for g in SS.grupos if g in usados]
                SS.pop("agr_prop", None)
                SS.aviso = f"🧩 {len(creados)} grupos creados"
                refrescar()
            if b2.button("Descartar", width="stretch"):
                SS.pop("agr_prop", None)
                st.rerun()

# ----------------------------------------------------------------------------
# Pestaña EPG y logos
# ----------------------------------------------------------------------------
with tab_epg:
    url_prov = epg_proveedor()
    st.subheader("1 · Cargar la guía (EPG)")
    c1, c2 = st.columns([3, 2])
    usar_prov = c1.checkbox(
        "EPG de tu proveedor" + (f"  ({re.sub(r'^https?://', '', url_prov).split('/')[0]})"
                                 if url_prov else " (no detectado)"),
        value=bool(url_prov), disabled=not url_prov, key="usar_prov")
    extra_urls = c1.text_area("Otras URLs de EPG (una por línea, .xml o .xml.gz)",
                              placeholder="https://www.tdtchannels.com/epg/TV.xml.gz",
                              height=80, key="epg_extra")
    ficheros = c2.file_uploader("…o archivos XMLTV", type=["xml", "gz"],
                                accept_multiple_files=True, key="epg_files")
    if st.button("📥 Cargar EPG", type="primary"):
        datos_epg = {"canales": {}, "ahora": {}, "siguiente": {}}
        fuentes, errores = [], []
        urls = ([url_prov] if usar_prov and url_prov else []) + \
            [u.strip() for u in extra_urls.splitlines() if u.strip()]
        with st.spinner("Descargando y leyendo la guía… (puede tardar con EPG grandes)"):
            for u in urls:
                try:
                    epg.parsear_xmltv(epg.descargar(u, SS.ua), datos_epg, u)
                    fuentes.append(u)
                except Exception as e:  # noqa: BLE001
                    errores.append(f"{ocultar(u)} → {ocultar(str(e))[:200]}")
            for f in ficheros or []:
                try:
                    epg.parsear_xmltv(f.getvalue(), datos_epg, f.name)
                except Exception as e:  # noqa: BLE001
                    errores.append(f"{f.name} → {e}")
        if datos_epg["canales"]:
            SS.epg, SS.epg_fuentes = datos_epg, fuentes
            SS.emp = epg.Emparejador({cid: c["nombres"]
                                      for cid, c in datos_epg["canales"].items()})
            SS.aviso = (f"📡 EPG cargado: {len(datos_epg['canales'])} canales, "
                        f"{len(datos_epg['ahora'])} con programa ahora")
        for e in errores:
            st.error(e)
        if datos_epg["canales"] and not errores:
            refrescar()

    E = SS.get("epg")
    canales_epg = E["canales"] if E else {}

    def emite(cid: str) -> str:
        if not cid or not E:
            return ""
        if cid not in canales_epg:
            return "✖ no está en el EPG"
        return E["ahora"].get(cid) or "· (sin programa ahora)"

    st.subheader("2 · Revisar y asignar")
    sin_id = df["tvg_id"].eq("")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Canales en el EPG", len(canales_epg) if E else "—")
    m2.metric("Sin tvg-id", int(sin_id.sum()))
    m3.metric("tvg-id que no está en el EPG",
              int((~sin_id & ~df["tvg_id"].isin(canales_epg)).sum()) if E else "—")
    m4.metric("Sin logo", int(df["logo"].eq("").sum()))
    if not E:
        st.info("Carga el EPG para ver qué emite cada canal y obtener sugerencias. "
                "Los logos de tv-logos y la edición manual funcionan sin EPG.")

    f1, f2, f3 = st.columns([2, 2, 2])
    g_epg = f1.selectbox("Grupo", ["(Todos)"] + SS.grupos, key="g_epg")
    ver = f2.selectbox("Mostrar", ["Todos", "Sin tvg-id", "tvg-id no encontrado en el EPG",
                                   "Sin logo", "Con sugerencia pendiente"], key="ver_epg")
    buscar_epg = f3.text_input("Buscar canal", key="buscar_epg")
    m = df["incluir"] | True
    if g_epg != "(Todos)":
        m &= df["grupo"] == g_epg
    if buscar_epg:
        m &= df["nombre"].str.contains(buscar_epg, case=False, regex=False)
    if ver == "Sin tvg-id":
        m &= sin_id
    elif ver == "tvg-id no encontrado en el EPG":
        m &= ~sin_id & ~df["tvg_id"].isin(canales_epg)
    elif ver == "Sin logo":
        m &= df["logo"].eq("")
    elif ver == "Con sugerencia pendiente":
        m &= df["sug_id"].ne("") & df["sug_id"].ne(df["tvg_id"])
    ids_filtro = df[m].sort_values(["grupo", "orden"], kind="stable").index.tolist()

    a1, a2, a3, a4 = st.columns([1.3, 1.6, 1.4, 1.6])
    if a1.button("🔎 Sugerir tvg-id", disabled=not E, width="stretch",
                 help="Compara el nombre de los canales filtrados con el EPG"):
        barra = st.progress(0.0, text="Buscando coincidencias…")
        for k, i in enumerate(ids_filtro, 1):
            sid, conf = SS.emp.sugerir(df.at[i, "nombre"])
            df.at[i, "sug_id"], df.at[i, "sug_conf"] = sid, float(conf)
            if k % 25 == 0:
                barra.progress(k / len(ids_filtro), text=f"{k}/{len(ids_filtro)}")
        SS.aviso = f"🔎 Sugerencias calculadas para {len(ids_filtro)} canales"
        refrescar()
    umbral = a2.slider("Aplicar si la confianza es ≥", 50, 100, 85, key="umbral_epg")
    modo_logo = a3.radio("Logo del EPG", ["Solo si no tiene", "Reemplazar", "No tocar"],
                         key="modo_logo")
    if a4.button("✅ Aplicar sugerencias", disabled=not E, width="stretch",
                 help="A los canales filtrados con confianza ≥ umbral"):
        n = 0
        for i in ids_filtro:
            sid, conf = df.at[i, "sug_id"], df.at[i, "sug_conf"]
            if sid and not pd.isna(conf) and conf >= umbral:
                df.at[i, "tvg_id"] = sid
                icono = canales_epg.get(sid, {}).get("icono", "")
                if icono and (modo_logo == "Reemplazar" or
                              (modo_logo == "Solo si no tiene" and not df.at[i, "logo"])):
                    df.at[i, "logo"] = icono
                n += 1
        SS.aviso = f"✅ tvg-id asignado a {n} canales"
        refrescar()

    l1, l2, _ = st.columns([2, 1.4, 2.6])
    if l1.button("🖼️ Buscar logos en tv-logos (GitHub)", width="stretch",
                 help="Para los canales filtrados que no tienen logo"):
        try:
            if "tvlogos" not in SS:
                with st.spinner("Descargando el índice de logos…"):
                    logos = epg.logos_tvlogos(SS.get("pais_logos", "spain"))
                    SS.tvlogos = (logos, epg.Emparejador({k: [k] for k in logos}))
            logos, emp_logos = SS.tvlogos
            n = 0
            for i in ids_filtro:
                if df.at[i, "logo"]:
                    continue
                nombre_logo, conf = emp_logos.sugerir(df.at[i, "nombre"])
                if nombre_logo and conf >= umbral:
                    df.at[i, "logo"] = logos[nombre_logo]
                    n += 1
            SS.aviso = f"🖼️ {n} logos encontrados en tv-logos"
            refrescar()
        except Exception as e:  # noqa: BLE001
            st.error(f"No se pudo consultar tv-logos: {e}")
    l2.selectbox("País de los logos", ["spain", "united-kingdom", "portugal", "france",
                                       "italy", "germany", "united-states"],
                 key="pais_logos", on_change=lambda: SS.pop("tvlogos", None))

    vista_e = df.loc[paginar(ids_filtro, "epg", f"{g_epg}|{ver}|{buscar_epg}"),
                     ["logo", "nombre", "grupo", "tvg_id", "sug_id", "sug_conf"]].copy()
    vista_e.insert(0, "ver", vista_e["logo"].where(vista_e["logo"].ne(""), PIXEL_VACIO))
    vista_e["emite"] = vista_e["tvg_id"].map(emite)
    vista_e["emite_sug"] = vista_e["sug_id"].map(lambda c: E["ahora"].get(c, "") if E
                                                 and c else "")
    with st.form(f"form_epg_{SS.ver}"):
        ed_e = st.data_editor(
            vista_e[["ver", "nombre", "grupo", "tvg_id", "emite", "sug_id", "sug_conf",
                     "emite_sug", "logo"]],
            hide_index=True, width="stretch", height=alto(len(vista_e)),
            column_config={
                "ver": st.column_config.ImageColumn("Logo", width=60),
                "nombre": st.column_config.TextColumn("Canal", width=210),
                "grupo": st.column_config.TextColumn("Grupo", width=130),
                "tvg_id": st.column_config.TextColumn("tvg-id", width=150,
                                                      help="Edítalo a mano si hace falta"),
                "emite": st.column_config.TextColumn("Emite ahora", width=200),
                "sug_id": st.column_config.TextColumn("Sugerido", width=150),
                "sug_conf": st.column_config.ProgressColumn("Conf.", min_value=0,
                                                            max_value=100, format="%d%%",
                                                            width=80),
                "emite_sug": st.column_config.TextColumn("Emite (sugerido)", width=200),
                "logo": st.column_config.TextColumn("URL del logo", width=160),
            },
            disabled=["ver", "nombre", "grupo", "emite", "sug_id", "sug_conf", "emite_sug"],
        )
        if st.form_submit_button("💾 Guardar cambios de tvg-id y logos", type="primary"):
            df.loc[ed_e.index, "tvg_id"] = ed_e["tvg_id"].fillna("").str.strip()
            df.loc[ed_e.index, "logo"] = ed_e["logo"].fillna("").str.strip()
            refrescar()

    st.subheader("3 · Buscar en el EPG y asignar a mano")
    if not E:
        st.caption("Disponible cuando cargues un EPG.")
    else:
        b1, b2 = st.columns([3, 2])
        texto_b = b1.text_input("Buscar en el EPG", placeholder="p. ej. laliga, dazn 1…",
                                key="buscar_en_epg")
        if texto_b:
            res = SS.emp.buscar(texto_b, 30)
            tabla_b = pd.DataFrame([{
                "Logo": canales_epg[c]["icono"] or None, "tvg-id": c,
                "Nombre": (canales_epg[c]["nombres"] or [c])[0],
                "Emite ahora": E["ahora"].get(c, ""), "Después": E["siguiente"].get(c, ""),
                "Parecido": p} for c, p in res])
            b1.dataframe(tabla_b, hide_index=True, width="stretch",
                         column_config={"Logo": st.column_config.ImageColumn(width=60),
                                        "Parecido": st.column_config.ProgressColumn(
                                            min_value=0, max_value=100, format="%d")})
            if res and ids_filtro:
                elegido = b2.selectbox("tvg-id a asignar", [c for c, _ in res],
                                       format_func=lambda c: f"{c} — "
                                       f"{(canales_epg[c]['nombres'] or [c])[0]}")
                canal_sel = b2.selectbox("Canal de tu lista (de los filtrados)",
                                         ids_filtro[:MAX_FILAS], index=None,
                                         placeholder="Elige el canal…",
                                         format_func=lambda i: f"{df.at[i, 'nombre']}  "
                                                               f"({df.at[i, 'grupo']})")
                coger_logo = b2.checkbox("Usar también el logo del EPG", value=True)
                if b2.button("➕ Asignar", type="primary", disabled=canal_sel is None):
                    df.at[canal_sel, "tvg_id"] = elegido
                    icono = canales_epg[elegido]["icono"]
                    if coger_logo and icono:
                        df.at[canal_sel, "logo"] = icono
                    SS.aviso = f"Asignado {elegido} a {df.at[canal_sel, 'nombre']}"
                    refrescar()

# ----------------------------------------------------------------------------
# Pestaña Exportar
# ----------------------------------------------------------------------------
with tab_exp:
    e1, e2 = st.columns(2)
    sin_caidos = e1.checkbox("Excluir canales caídos", value=True)
    solo_probados = e1.checkbox("Solo canales probados", value=False)
    marcar = e1.checkbox("Añadir la calidad al nombre  →  «Canal [Buena 72]»")
    con_epg = e1.checkbox("Incluir la URL del EPG en la cabecera (url-tvg)", value=True,
                          disabled=not SS.get("epg_fuentes"),
                          help="Así el reproductor carga la guía automáticamente")
    nota_min = e2.slider("Nota mínima (los no probados no se filtran)", 0, 100, 0)
    nombre_arch = e2.text_input("Nombre del archivo", "mi_lista.m3u")

    exp = canales_exportables(sin_caidos, nota_min, solo_probados)
    texto_m3u = generar_m3u(exp, marcar, con_epg)
    st.metric("Canales en la nueva lista", len(exp),
              help=f"En {exp['grupo'].nunique()} grupos")

    nombre_final = (nombre_arch.strip() or "mi_lista.m3u")
    if not nombre_final.lower().endswith((".m3u", ".m3u8")):
        nombre_final += ".m3u"

    st.markdown("##### 💾 Guardar en tu PC")
    g1, g2 = st.columns([4, 1.3])
    carpeta = g1.text_input("Carpeta de destino", key="carpeta_export",
                            value=str(Path(__file__).resolve().parent / "listas_exportadas"),
                            help="Se crea si no existe")
    g2.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    if g2.button("💾 Guardar", type="primary", width="stretch", disabled=exp.empty):
        try:
            destino_dir = Path(carpeta.strip().strip('"')).expanduser()
            destino_dir.mkdir(parents=True, exist_ok=True)
            ruta = destino_dir / nombre_final
            existia = ruta.exists()
            ruta.write_text(texto_m3u, encoding="utf-8")
            st.success(f"✔ Lista guardada{' (sobrescrita)' if existia else ''}: "
                       f"**{ruta}** — {len(exp)} canales")
        except Exception as e:  # noqa: BLE001
            st.error(f"No se pudo guardar en «{carpeta}»: {e}")

    st.markdown("##### ⬇️ O descargar con el navegador")
    d1, d2, d3 = st.columns(3)
    d1.download_button("⬇️ Descargar lista M3U", texto_m3u.encode("utf-8"),
                       file_name=nombre_final,
                       mime="audio/x-mpegurl", width="stretch")
    informe = exp[["grupo", "nombre", "tvg_id", "logo", "calidad", "nota", "velocidad",
                   "ratio",
                   "tipo", "error", "url"]]
    d2.download_button("⬇️ Informe CSV",
                       informe.to_csv(sep=";", index=False, decimal=",")
                       .encode("utf-8-sig"),
                       file_name="informe_canales.csv", mime="text/csv",
                       width="stretch")
    d3.download_button("💾 Guardar proyecto (.json)", proyecto_json().encode("utf-8"),
                       file_name="proyecto_m3u.json", mime="application/json",
                       width="stretch",
                       help="Guarda todo (grupos, orden, pruebas) para seguir otro día")

    with st.expander("Vista previa (primeras 40 líneas)"):
        st.code("\n".join(texto_m3u.splitlines()[:40]), language="text")
