# -*- coding: utf-8 -*-
"""Lo usa crear_exe.bat: convierte paypal.txt en un módulo que va compilado DENTRO
del .exe (ofuscado), para que en el PC donde se instale no haya ningún archivo
con el enlace de PayPal que se pueda ver o cambiar."""
import base64
from pathlib import Path

origen = Path(__file__).with_name("paypal.txt")
valor = ""
if origen.exists():
    lineas = [l.strip() for l in origen.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
    valor = lineas[0] if lineas else ""
codificado = base64.b64encode(valor[::-1].encode("utf-8")).decode("ascii")
Path(__file__).with_name("donacion_cfg.py").write_text(
    "import base64 as _b\n"
    f"ENLACE = _b.b64decode('{codificado}').decode('utf-8')[::-1]\n",
    encoding="utf-8")
print("Donación:", "incluida dentro del .exe" if valor else "sin configurar (no hay paypal.txt)")
