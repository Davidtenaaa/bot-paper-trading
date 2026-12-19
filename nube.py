"""
Ejecuta UNA revisión del bot (dinero ficticio) y termina.
Lo lanza GitHub Actions cada 15 minutos (ver .github/workflows/bot.yml).
Guarda el progreso (cifrado) y actualiza la web visual (docs/index.html).

Empezar de cero: en GitHub > Actions > "Bot paper trading" > Run workflow,
escribe la cantidad ficticia en "capital" y pulsa Run workflow.
"""
import os
import sys

import bot_en_vivo as vivo
import panel

vivo.MINUTOS_ENTRE_REVISIONES = 15   # En la nube revisa cada 15 minutos


def main():
    capital = (sys.argv[1] if len(sys.argv) > 1 else "").strip().replace(",", ".")
    if capital:
        c = float(capital)
        if c <= 0:
            raise SystemExit("La cantidad tiene que ser mayor que 0.")
        vivo.guardar_estado(vivo.estado_inicial(c))
        print(f"Reiniciado con {c:,.2f} ficticios.")
    vivo._ciclo()
    panel.generar(vivo.cargar_estado(), os.environ["PANEL_PASSWORD"])
    print("Web actualizada (docs/index.html).")


if __name__ == "__main__":
    main()
