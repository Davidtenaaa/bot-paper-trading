"""
Buscador de oportunidades: analiza ~580 acciones, criptos y fondos UNA vez al día
con las mismas reglas sencillas del semáforo de "Ideas".
Guarda el resultado cifrado en screener.cifrado (lo lee panel.py).

NO es una recomendación de inversión: son reglas técnicas sencillas que no saben el futuro.
"""
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

import panel

CARPETA = os.path.dirname(os.path.abspath(__file__))
ARCHIVO = os.path.join(CARPETA, "cache", "screener.cifrado")
HORAS_ENTRE_ANALISIS = 20
LOTE = 100


def leer_lista():
    with open(os.path.join(CARPETA, "lista_activos.csv"), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def toca_analizar(forzar):
    if forzar or not os.path.exists(ARCHIVO):
        return True
    with open(ARCHIVO, encoding="utf-8") as f:
        guardado = json.load(f)
    if guardado.get("lista") != huella_lista():     # se añadieron o quitaron activos
        return True
    return time.time() - guardado.get("creado", 0) > HORAS_ENTRE_ANALISIS * 3600


def huella_lista():
    import hashlib
    with open(os.path.join(CARPETA, "lista_activos.csv"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def descargar(simbolos):
    cierres = {}
    for i in range(0, len(simbolos), LOTE):
        lote = simbolos[i:i + LOTE]
        df = yf.download(lote, period="5y", interval="1d", auto_adjust=True,
                         progress=False, group_by="ticker", threads=True)
        for s in lote:
            try:
                c = df[s]["Close"].dropna()
                if len(c) >= MIN_DIAS:
                    cierres[s] = c[~c.index.duplicated(keep="first")].sort_index()
            except KeyError:
                pass
        time.sleep(2)
    return cierres


MIN_DIAS = 15          # empresas recién salidas a bolsa (p. ej. Anthropic) también entran
DIAS_SEMAFORO = 220    # con menos historial no hay semáforo ni estadísticas fiables

HORIZONTES = {"3m": 91, "6m": 182, "1a": 365, "2a": 730}


def reparto(close, dias):
    """Percentiles 0,5,...,100 de la rentabilidad (%) tras 'dias', mirando todo el pasado."""
    fechas = close.index
    limite = fechas + pd.Timedelta(days=dias)
    ok = limite <= fechas[-1]
    if ok.sum() < 120:
        return None
    futuro = panel.precio_en(close, limite[ok])
    ret = (futuro / close.values[ok] - 1) * 100
    return [round(float(x), 1) for x in np.percentile(ret, range(0, 101, 5))]


def sig(v):
    return float(f"{float(v):.5g}")


def patrones(close):
    """Datos para la ficha: precio semanal de 2 años, máximos/mínimos y cruces de medias."""
    sem = close.resample("W-FRI").last().dropna().iloc[-105:]
    ult = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
    sma50, sma200 = close.rolling(50).mean(), close.rolling(200).mean()
    encima = (sma50 > sma200)[sma200.notna()]
    cruce = None
    if len(encima) > 1:
        cambios = encima.ne(encima.shift()).iloc[1:]
        if cambios.any():
            f = cambios[cambios].index[-1]
            cruce = {"tipo": "dorado" if encima.loc[f] else "muerte", "fecha": f.strftime("%d/%m/%Y")}
    return {"w": [sig(v) for v in sem.values], "w0": sem.index[0].strftime("%Y-%m-%d"),
            "max52": sig(ult.max()), "min52": sig(ult.min()),
            "sma50": sig(sma50.iloc[-1]), "sma200": None if np.isnan(sma200.iloc[-1]) else sig(sma200.iloc[-1]),
            "alcista_fondo": bool(encima.iloc[-1]) if len(encima) else None, "cruce": cruce}


def analizar(fila, close):
    r = close.pct_change().dropna()
    anios = (close.index[-1] - close.index[0]).days / 365.25
    vol = float(r.std() * np.sqrt(len(close) / anios) * 100)
    st = panel.estadisticas(close)
    i = panel.idea(close)
    spark = close.iloc[-120:]
    paso = max(1, len(spark) // 40)
    res = {
        "s": fila["simbolo"], "n": fila["nombre"], "m": fila["mercado"], "sec": fila["sector"],
        "p": round(float(close.iloc[-1]), 6),
        "c1d": panel.cambio(close, 1), "c1s": panel.cambio(close, 7),
        "c1m": panel.cambio(close, 30), "c1a": panel.cambio(close, 365),
        "nota": i["nota"], "et": i["etiqueta"], "rsi": i["rsi"],
        "raz": [[r_["ok"], r_["texto"]] for r_ in i["razones"]],
        "vol": round(vol, 1), "riesgo": st["riesgo"], "dd": st["peor_caida"],  # en todo el periodo descargado (hasta 5 años)
        "prob": st["prob_sube_30d"], "p10": st["prob_sube_10_30d"], "m10": st["prob_baja_10_30d"],
        "anios": round(anios, 1),
        "q": {k: reparto(close, d) for k, d in HORIZONTES.items()},
        "fx": patrones(close),
        "spark": [round(float(v), 6) for v in spark.values[::paso]],
    }
    if len(close) < DIAS_SEMAFORO:   # recién salida a bolsa: sin semáforo ni probabilidades
        dias = len(close)
        res.update({"nota": 50, "et": "Nueva en bolsa", "prob": None, "p10": None, "m10": None,
                    "raz": [[None, f"Lleva poco en bolsa ({dias} días de cotización): aún no hay historial "
                                    "suficiente para el semáforo ni para las probabilidades."]]})
    return res


def main():
    forzar = "--forzar" in sys.argv
    password = os.environ["PANEL_PASSWORD"]
    if not toca_analizar(forzar):
        print("Buscador: ya se analizó hace menos de", HORAS_ENTRE_ANALISIS, "horas.")
        return
    lista = leer_lista()
    cierres = descargar([f["simbolo"] for f in lista])
    resultados = []
    for f in lista:
        if f["simbolo"] in cierres:
            try:
                resultados.append(analizar(f, cierres[f["simbolo"]]))
            except Exception as e:
                print("  Fallo al analizar", f["simbolo"], str(e)[:80])
    print(f"Buscador: {len(resultados)} de {len(lista)} activos analizados.")
    if len(resultados) < len(lista) // 2:
        print("Demasiados fallos de descarga; se mantiene el análisis anterior.")
        return
    datos = {"fecha": datetime.now().strftime("%d/%m/%Y %H:%M"), "activos": resultados}
    paquete = panel.cifrar(panel.a_json(datos), password, comprimir=True)
    paquete["creado"] = time.time()
    paquete["lista"] = huella_lista()
    os.makedirs(os.path.dirname(ARCHIVO), exist_ok=True)
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(paquete, f)


if __name__ == "__main__":
    main()
