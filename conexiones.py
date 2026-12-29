#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
conexiones.py — Guarda las conexiones (Xtream y URLs de listas) para no tener
que escribirlas cada vez.

Se guardan en «conexiones_guardadas.json», junto al editor. Las contraseñas y
URLs van cifradas con DPAPI de Windows: solo tu usuario de Windows, en este PC,
puede descifrarlas. En otros sistemas se guardan solo ofuscadas (base64).
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ARCHIVO = Path(__file__).with_name("conexiones_guardadas.json")


# ----------------------------------------------------------------------------
# Cifrado DPAPI (Windows) con ctypes — sin librerías externas
# ----------------------------------------------------------------------------
def _dpapi(datos: bytes, cifrar: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(datos, len(datos))
    entrada = BLOB(len(datos), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    salida = BLOB()
    funcion = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    if not funcion(ctypes.byref(entrada), None, None, None, None, 0, ctypes.byref(salida)):
        raise OSError("DPAPI no pudo procesar los datos")
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        kernel32.LocalFree(salida.pbData)


def cifrar(texto: str) -> str:
    datos = (texto or "").encode("utf-8")
    if sys.platform == "win32":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(datos, True)).decode()
        except Exception:  # noqa: BLE001
            pass
    return "b64:" + base64.b64encode(datos).decode()


def descifrar(valor: str) -> str:
    try:
        tipo, _, dato = (valor or "").partition(":")
        raw = base64.b64decode(dato)
        if tipo == "dpapi":
            raw = _dpapi(raw, False)
        return raw.decode("utf-8")
    except Exception:  # noqa: BLE001
        return ""  # p. ej. archivo copiado de otro PC/usuario


# ----------------------------------------------------------------------------
# Lectura / escritura
# ----------------------------------------------------------------------------
def cargar() -> dict:
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _guardar(datos: dict) -> None:
    ARCHIVO.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def guardar_xtream(nombre: str, servidor: str, usuario: str, clave: str,
                   formato: str = "ts") -> None:
    datos = cargar()
    datos[nombre] = {"tipo": "xtream", "servidor": servidor, "usuario": usuario,
                     "clave": cifrar(clave), "formato": formato}
    _guardar(datos)


def guardar_url(nombre: str, url: str) -> None:
    datos = cargar()
    datos[nombre] = {"tipo": "url", "url": cifrar(url)}
    _guardar(datos)


def borrar(nombre: str) -> None:
    datos = cargar()
    if datos.pop(nombre, None) is not None:
        _guardar(datos)


def de_tipo(tipo: str) -> dict:
    return {n: c for n, c in cargar().items() if c.get("tipo") == tipo}
