"""
Ejecuta UNA revisión del bot (dinero ficticio) y termina.
Lo lanza GitHub Actions cada 15 minutos (ver .github/workflows/reloj.yml y bot.yml).
Guarda el progreso (cifrado) y actualiza la web visual (docs/index.html).

Empezar de cero: en GitHub > Actions > "Bot paper trading" > Run workflow,
escribe la cantidad ficticia en "capital" y pulsa Run workflow.
Añadir dinero sin reiniciar: igual, pero escribiendo la cantidad en "anadir".
"""
import math
import os
import re
import sys

import bot_en_vivo as vivo
import panel

vivo.MINUTOS_ENTRE_REVISIONES = 15   # En la nube revisa cada 15 minutos


def leer_cantidad(texto):
    """'500', '99,50', '1.000' o '1.000,50' -> número. None si está vacío."""
    texto = texto.strip()
    if not texto:
        return None
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", texto):    # puntos de miles, a la española
        texto = texto.replace(".", "")
    try:
        c = float(texto.replace(",", "."))
    except ValueError:
        raise SystemExit("Escribe solo el número, por ejemplo 500.")
    if not math.isfinite(c) or c <= 0:
        raise SystemExit("La cantidad tiene que ser mayor que 0.")
    return c


def main():
    c = leer_cantidad(sys.argv[1] if len(sys.argv) > 1 else "")
    mas = leer_cantidad(sys.argv[2] if len(sys.argv) > 2 else "")
    if c and mas:
        raise SystemExit("Rellena solo una casilla: añadir dinero o empezar de cero, no las dos.")
    if c:
        vivo.guardar_estado(vivo.estado_inicial(c))
        print(f"Reiniciado con {c:,.2f} ficticios.")
    if mas:
        est = vivo.cargar_estado()
        if vivo.anadir_dinero(est, mas, os.environ.get("GITHUB_RUN_ID")):
            vivo.guardar_estado(est)
            print(f"Añadidos {mas:,.2f} ficticios sin reiniciar.")
        else:
            print("Este dinero ya se había añadido; no se suma otra vez.")
    vivo._ciclo()
    panel.generar(vivo.cargar_estado(), os.environ["PANEL_PASSWORD"])
    print("Web actualizada (docs/index.html).")


if __name__ == "__main__":
    main()
