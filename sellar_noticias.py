"""
Lo usa la tarea programada de Claude Code que lee las noticias.
Uso:  python sellar_noticias.py analisis.json
Cifra el análisis con la clave pública (noticias_clave.txt) y lo guarda en noticias_ia.sobre.
Solo GitHub Actions puede abrirlo (la clave privada sale de la contraseña del panel).

Formato de analisis.json:
{"resumen": "2-3 frases", "animo": "positivo|negativo|mixto|tranquilo",
 "eventos": [{"titulo": "...", "explicacion": "1-2 frases sencillas",
              "impacto": "sube|baja|incierto", "fuerza": 1|2|3,
              "sectores": [de la lista SECTORES], "activos": [símbolos de lista_activos.csv],
              "fuentes": [{"ti": "titular", "fu": "medio", "fe": "AAAA-MM-DD HH:MM", "u": "https://..."}]}]}
"""
import csv
import json
import os
import sys

import noticias_ia as n


def main():
    with open(sys.argv[1], encoding="utf-8") as f:
        datos = json.load(f)
    with open(os.path.join(n.CARPETA, "lista_activos.csv"), encoding="utf-8") as f:
        simbolos = {r["simbolo"] for r in csv.DictReader(f)}
    problemas = []
    for i, e in enumerate(datos.get("eventos", [])):
        malos = [s for s in e.get("sectores", []) if s not in n.SECTORES]
        if malos:
            problemas.append(f"evento {i}: sectores no válidos {malos}")
        desconocidos = [s for s in e.get("activos", []) if s not in simbolos]
        if desconocidos:
            problemas.append(f"evento {i}: símbolos que no están en lista_activos.csv {desconocidos} (se ignorarán)")
    if datos.get("animo") not in ("positivo", "negativo", "mixto", "tranquilo"):
        problemas.append("animo no válido")
    for p in problemas:
        print("Aviso:", p)
    with open(n.CLAVE_PUB) as f:
        sobre = n.sellar(datos, f.read().strip())
    with open(n.SOBRE, "w", encoding="utf-8") as f:
        json.dump(sobre, f)
    print(f"Guardado {n.SOBRE} con {len(datos.get('eventos', []))} acontecimientos.")
    print("Sectores válidos:", ", ".join(n.SECTORES))


if __name__ == "__main__":
    main()
