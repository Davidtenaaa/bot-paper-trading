"""
Recoge, poco a poco, la opinión de los analistas y las últimas noticias de cada activo
(fuente: Yahoo Finance). En cada revisión actualiza solo unos pocos activos para no
saturar a Yahoo; en unas horas los tiene todos y luego los va refrescando.
Se guarda cifrado en cache/extra.cifrado.
"""
import json
import os
import time
from datetime import datetime

import re

import yfinance as yf

import panel

CARPETA = os.path.dirname(os.path.abspath(__file__))
ARCHIVO = os.path.join(CARPETA, "cache", "extra.cifrado")
POR_REVISION = 25   # ~25 cada 15 min: cada activo se refresca unas 4 veces al día


def leer(password):
    if not os.path.exists(ARCHIVO):
        return {}
    with open(ARCHIVO, encoding="utf-8") as f:
        paquete = json.load(f)
    for p in (panel.limpiar(password), password):
        try:
            return json.loads(panel.descifrar(paquete, p))
        except Exception:
            pass
    return {}


def guardar(datos, password):
    os.makedirs(os.path.dirname(ARCHIVO), exist_ok=True)
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(panel.cifrar(panel.a_json(datos), password, comprimir=True), f)


# Tono de la noticia por palabras clave (en inglés). Es una aproximación sencilla: puede fallar.
POSITIVAS = r"beats?|surges?|soars?|jumps?|rall(y|ies)|record high|upgraded?|raises? (guidance|forecast|outlook)|strong(er)?|growth|profits?|gains?|outperform|bullish|approv(al|ed)|wins?|partnership|expands?|boosts?|rebounds?|tops? estimates|buyback|dividend (hike|increase)|breakthrough|optimis(m|tic)"
NEGATIVAS = r"miss(es|ed)?|plunges?|plummets?|drops?|falls?|slumps?|tumbles?|sinks?|downgraded?|cuts? (guidance|forecast|outlook|jobs)|lawsuits?|probe|investigation|fraud|recalls?|layoffs?|bearish|loss(es)?|warns?|warning|weak(er|ness)?|declines?|sell-?off|crash(es)?|bankrupt(cy)?|delays?|fined?|sanctions?|hack(ed)?|tariffs?|recession|fears?|slowdown"


def tono(texto):
    t = texto.lower()
    pos = len(re.findall(rf"\b({POSITIVAS})\b", t))
    neg = len(re.findall(rf"\b({NEGATIVAS})\b", t))
    return 1 if pos > neg else -1 if neg > pos else 0


def url_segura(n):
    for k in ("clickThroughUrl", "canonicalUrl"):
        u = ((n.get(k) or {}).get("url")) or ""
        if u.startswith("https://"):
            return u
    return None


def recoger(simbolo, con_analistas=True):
    t = yf.Ticker(simbolo)
    out = {"t": time.time()}
    try:
        if not con_analistas:
            raise LookupError
        pt = t.get_analyst_price_targets() or {}
        if pt.get("mean"):
            out["obj"] = {k: pt.get(k) for k in ("low", "mean", "median", "high")}
    except Exception:
        pass
    try:
        if not con_analistas:
            raise LookupError
        rs = t.get_recommendations_summary()
        if rs is not None and len(rs):
            fila = rs.iloc[0]
            out["rec"] = {k: int(fila.get(k, 0) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")}
    except Exception:
        pass
    noticias = []
    try:
        for n in t.get_news(count=6) or []:
            c = n.get("content", n)
            titulo = (c.get("title") or "").strip()
            if not titulo:
                continue
            resumen = c.get("summary") or ""
            noticias.append({"ti": titulo[:180], "re": resumen[:220], "to": tono(titulo + " " + resumen),
                             "fu": ((c.get("provider") or {}).get("displayName") or "")[:40],
                             "fe": (c.get("pubDate") or "")[:10], "u": url_segura(c)})
            if len(noticias) == 4:
                break
    except Exception:
        pass
    out["not"] = noticias
    return out


def main():
    password = os.environ["PANEL_PASSWORD"]
    datos = leer(password)
    buscador = panel.leer_buscador(password)
    if not buscador:
        print("Extra: aún no hay buscador.")
        return
    prioridad = {a: i for i, a in enumerate(["BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD", "GC=F", "SPY"])}
    activos = sorted(buscador["activos"],
                     key=lambda a: (a["s"] in datos, datos.get(a["s"], {}).get("t", 0),
                                    prioridad.get(a["s"], 99), -a["nota"]))
    faltan = sum(1 for a in buscador["activos"] if a["s"] not in datos)
    cuantos = 100 if faltan else POR_REVISION     # al principio, más deprisa
    hechos = 0
    for a in activos[:cuantos]:
        try:
            datos[a["s"]] = recoger(a["s"], a["m"] not in ("Cripto", "Fondos e índices"))
            hechos += 1
        except Exception as e:
            print("  Extra: fallo en", a["s"], str(e)[:80])
        time.sleep(0.5)
    guardar(datos, password)
    print(f"Extra: {hechos} activos actualizados; {len(datos)} con datos de analistas/noticias; faltan {max(faltan - hechos, 0)}.")


if __name__ == "__main__":
    main()
