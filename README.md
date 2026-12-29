<p align="center"><img src="logo_mardamax.png" width="120" alt="MARDAMAX EDITOR M3U"></p>

# MARDAMAX EDITOR M3U

Editor de listas **M3U / IPTV** para Windows: prueba la calidad de los canales, organízalos en grupos,
asigna la guía (EPG) y los logos, y genera tu lista a medida.

## ⬇️ Descargar (sin instalar nada)

1. Ve a **[Releases](../../releases)** y descarga `MARDAMAX_EDITOR_M3U.zip`.
2. Descomprime la carpeta donde quieras (por ejemplo, en *Documentos*).
3. Abre **`MARDAMAX EDITOR M3U.exe`**. No hace falta tener Python instalado.

> Si Windows muestra «Windows protegió su PC», pulsa *Más información → Ejecutar de todas formas*
> (el programa no está firmado digitalmente). Requiere Windows 10 u 11 de 64 bits.

## ✨ Funciones

- **Cargar listas**: cuenta Xtream Codes (con conexiones guardadas y contraseña cifrada), archivo `.m3u`, URL o proyecto guardado. **Fusionar** varias listas en una.
- **Probar canales**: latencia, velocidad y fluidez (TS y HLS), con nota de 0 a 100. Se identifica como TiviMate, Smarters, ExoPlayer, VLC o Kodi (muchos servidores filtran por app).
- **Canales**: filtros, marcar toda la lista o lo filtrado, mover, copiar, incluir/excluir, eliminar, editar.
- **Grupos**: crear, renombrar, ordenar, borrar varios a la vez y ordenar los canales de cada grupo.
- **Limpieza por texto**: «eliminar todo excepto lo que contenga…» (p. ej. `|ES|`, `ES -`).
- **Agrupar automáticamente**: por nombre igual o parecido, por palabras clave o **por idioma/país**.
- **EPG y logos**: EPG del proveedor o cualquier XMLTV, sugerencias con % de confianza, «qué emite ahora» y logos de [tv-logos](https://github.com/tv-logo/tv-logos).
- **Exportar**: lista `.m3u` con `tvg-id`, `tvg-logo` y `url-tvg`, informe CSV y proyecto para seguir otro día.

## 🐍 Ejecutar desde el código

```bash
pip install streamlit pandas requests
python -m streamlit run editor_m3u.py
```

| Archivo | Para qué |
|---|---|
| `editor_m3u.py` | Aplicación principal (Streamlit) |
| `m3u_tester.py` | Lectura de M3U, Xtream y pruebas de calidad (también por línea de comandos) |
| `epg_tools.py` | EPG (XMLTV), emparejado de nombres, agrupado e idiomas |
| `conexiones.py` | Conexiones guardadas (cifradas con DPAPI de Windows) |
| `generar_m3u_xtream.py` | Crear un `.m3u` desde una cuenta Xtream por consola |
| `diagnostico_canal.py` | Diagnosticar por qué un canal no responde (403, User-Agent…) |
| `lanzador.py` | Arranque como aplicación de escritorio (ventana propia) |

## 🛠️ Crear el `.exe`

1. *(Opcional)* Crea `paypal.txt` con tu correo o enlace de PayPal para el botón de donación: se guarda **dentro** del `.exe`, no como archivo visible.
2. Doble clic en **`preparar_distribucion.bat`**: genera el ejecutable con PyInstaller y deja en `..\DISTRIBUCION` una carpeta limpia y el `.zip` para publicar.

`crear_exe.bat` solo genera el ejecutable (en `dist\`) para uso propio.

## ⚠️ Aviso

Esta herramienta solo edita y prueba listas que ya tienes. No incluye ni facilita ningún contenido ni lista de canales.
Usa únicamente servicios y listas que tengas derecho a utilizar.

## 💜 Apoyar el proyecto

Si te resulta útil, puedes apoyarlo con el botón **«Donar con PayPal»** de la aplicación.
