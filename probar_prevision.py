"""
¿Acierta la previsión? Prueba "a ciegas" en el pasado.

Para muchos activos y muchas fechas pasadas, hace la previsión usando SOLO los
datos anteriores a esa fecha (como si no supiera lo que pasó después) y luego
la compara con lo que ocurrió de verdad 3, 6 y 12 meses más tarde.
Se repite una vez al mes. Resultado en cache/acierto.json (lo lee panel.py).
"""
import csv
import json
import os
import random
import sys
import time

import numpy as np
import pandas as pd
import yfinance as yf

import panel

CARPETA = os.path.dirname(os.path.abspath(__file__))
ARCHIVO = os.path.join(CARPETA, "cache", "acierto.json")
HORIZONTES = {"3m": 91, "6m": 182, "1a": 365}
VENTANA_HISTORIA = 5 * 365      # la previsión mira 5 años hacia atrás, igual que la web
CADA_DIAS = 14


def muestra():
    with open(os.path.join(CARPETA, "lista_activos.csv"), encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    fijos = {"BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD", "GLD", "SPY", "QQQ", "AAPL", "TSLA", "MSFT", "NVDA", "AMZN"}
    eeuu = [f for f in filas if f["mercado"] == "EE.UU." and f["simbolo"] not in fijos]
    random.Random(42).shuffle(eeuu)
    elegidos = [f for f in filas if f["simbolo"] in fijos]
    elegidos += eeuu[:50]
    elegidos += [f for f in filas if f["mercado"] in ("España", "Cripto", "Fondos e índices") and f["simbolo"] not in fijos]
    return elegidos


def reparto(hist, dias):
    fechas = hist.index
    limite = fechas + pd.Timedelta(days=dias)
    ok = limite <= fechas[-1]
    if ok.sum() < 120:
        return None
    futuro = panel.precio_en(hist, limite[ok])
    ret = (futuro / hist.values[ok] - 1) * 100
    return np.percentile(ret, [10, 50, 90]), float((ret > 0).mean() * 100)


def evaluar(close):
    filas = []
    inicio = close.index[0] + pd.Timedelta(days=3 * 365)       # al menos 3 años de historia
    fechas = pd.date_range(inicio, close.index[-1] - pd.Timedelta(days=91), freq=f"{CADA_DIAS}D")
    for t in fechas:
        hist = close[(close.index <= t) & (close.index > t - pd.Timedelta(days=VENTANA_HISTORIA))]
        if len(hist) < 250:
            continue
        p0 = hist.iloc[-1]
        nota = panel.idea(hist)["nota"]
        for k, d in HORIZONTES.items():
            objetivo = hist.index[-1] + pd.Timedelta(days=d)
            if objetivo > close.index[-1]:
                continue
            r = reparto(hist, d)
            if r is None:
                continue
            (q10, q50, q90), p_sube = r
            real = float(panel.precio_en(close, pd.DatetimeIndex([objetivo]))[0] / p0 - 1) * 100
            filas.append({"h": k, "q10": q10, "q50": q50, "q90": q90, "p": p_sube, "real": real, "nota": nota})
    return filas


def resumir(filas):
    df = pd.DataFrame(filas)
    if df.empty:
        return None
    dentro = ((df.real >= df.q10) & (df.real <= df.q90)).mean() * 100
    alcistas, bajistas = df[df.p >= 60], df[df.p <= 40]
    fav, neu, des = df[df.nota >= 65], df[(df.nota >= 40) & (df.nota < 65)], df[df.nota < 40]
    def subio(x):
        return None if len(x) < 30 else round(float((x.real > 0).mean() * 100), 1)
    return {
        "n": int(len(df)),
        "dentro_rango": round(float(dentro), 1),                       # ideal: 80
        "por_encima_mediana": round(float((df.real > df.q50).mean() * 100), 1),   # ideal: 50
        "error_medio": round(float((df.real - df.q50).abs().median()), 1),
        "subio_total": round(float((df.real > 0).mean() * 100), 1),
        "n_alcista": int(len(alcistas)), "n_bajista": int(len(bajistas)),
        "subio_si_prevision_alcista": subio(alcistas),
        "subio_si_prevision_bajista": subio(bajistas),
        "semaforo": {n: {"n": int(len(x)), "subio": subio(x),
                         "media": None if len(x) < 30 else round(float(x.real.median()), 1)}
                     for n, x in (("Favorable", fav), ("Neutral", neu), ("Desfavorable", des))},
    }


def main():
    forzar = "--forzar" in sys.argv
    if not forzar and os.path.exists(ARCHIVO) and time.time() - os.path.getmtime(ARCHIVO) < 30 * 86400:
        print("Prueba de la previsión: ya hecha este mes.")
        return
    activos = muestra()
    simbolos = [a["simbolo"] for a in activos]
    df = yf.download(simbolos, period="10y", interval="1d", auto_adjust=True, progress=False,
                     group_by="ticker", threads=True)
    por_mercado, todas, n_activos = {}, [], 0
    for a in activos:
        try:
            c = df[a["simbolo"]]["Close"].dropna()
            c = c[~c.index.duplicated(keep="first")].sort_index()
        except KeyError:
            continue
        if len(c) < 4 * 250:
            continue
        filas = evaluar(c)
        for fila in filas:
            fila["m"] = a["mercado"]
        todas += filas
        n_activos += 1
    resultado = {"fecha": time.strftime("%d/%m/%Y"), "activos": n_activos, "por_plazo": {}, "por_mercado": {}}
    tabla = pd.DataFrame(todas)
    for k in HORIZONTES:
        resultado["por_plazo"][k] = resumir(tabla[tabla.h == k].to_dict("records"))
    for m in sorted(tabla.m.unique()):
        resultado["por_mercado"][m] = resumir(tabla[(tabla.m == m) & (tabla.h == "1a")].to_dict("records"))
    os.makedirs(os.path.dirname(ARCHIVO), exist_ok=True)
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(panel.sin_nan(resultado), f, ensure_ascii=False)
    print(json.dumps(panel.sin_nan(resultado), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
