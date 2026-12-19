"""
Compara, con datos reales de los últimos 5 años, la estrategia del bot
(seguir la tendencia) con estrategias que intentan "adivinar" el suelo.
Todas con dinero ficticio, comisión 0,10% y sobrecoste 0,05% por operación.
"""
import contextlib
import io
import json
import sys

import numpy as np
import pandas as pd

import bot_paper_trading as bot
import panel

ACTIVOS = {"BTC-USD": "Bitcoin", "ETH-USD": "Ethereum", "SOL-USD": "Solana", "DOGE-USD": "Dogecoin",
           "GC=F": "Oro", "SPY": "S&P 500", "QQQ": "Nasdaq 100", "AAPL": "Apple", "TSLA": "Tesla",
           "SAN.MC": "Santander"}


def senal_cruce(cond_entrar, cond_salir):
    s = pd.Series(0, index=cond_entrar.index)
    s[cond_entrar & ~cond_entrar.shift(1, fill_value=False)] = 1
    s[cond_salir & ~cond_salir.shift(1, fill_value=False)] = -1
    return s


def rsi_serie(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def correr(df, senal, sl, tp):
    cfg = dict(bot.CONFIG, CAPITAL_INICIAL=100.0, STOP_LOSS_PCT=sl, TAKE_PROFIT_PCT=tp)
    d = df.copy()
    d["SEÑAL"] = senal.values
    d.iloc[:200, d.columns.get_loc("SEÑAL")] = 0
    curva, ops, _, com = bot.ejecutar_backtest(d, cfg)
    m = bot.calcular_metricas(curva, ops, d, cfg, com)
    return {"final": round(float(curva.iloc[-1]), 1), "ops": int(m["n_ops"]),
            "aciertos": round(m["win_rate"]), "peor_caida": round(m["max_dd"])}


def dca(df):
    """Mete la misma cantidad cada mes (100 € repartidos entre todos los meses)."""
    d = df.iloc[200:]
    primeros = d.groupby([d.index.year, d.index.month]).head(1)
    parte = 100 / len(primeros)
    k = (1 - 0.001) / (1 + 0.001) * (1 - 0.0005) / (1 + 0.0005)
    unidades = (parte / primeros["Open"]).sum() * k
    return {"final": round(float(unidades * d["Close"].iloc[-1]), 1), "ops": len(primeros),
            "aciertos": None, "peor_caida": None}


def comparar(simbolo):
    with contextlib.redirect_stdout(io.StringIO()):
        df = bot.descargar_datos(simbolo, "5y", "1d")
    c = df["Close"]
    ema_r, ema_l = c.ewm(span=9, adjust=False).mean(), c.ewm(span=21, adjust=False).mean()
    r = rsi_serie(c)
    caida = c / c.rolling(90).max() - 1
    res = {
        "Tu bot (seguir la tendencia)": correr(df, senal_cruce(ema_r > ema_l, ema_r < ema_l), 5.0, 15.0),
        "Adivina A: compra si RSI < 30, vende si RSI > 55": correr(df, senal_cruce(r < 30, r > 55), 15.0, None),
        "Adivina B: compra si cae -20% desde su máximo de 3 meses, vende a +15% o -15%":
            correr(df, senal_cruce(caida <= -0.20, pd.Series(False, index=c.index)), 15.0, 15.0),
        "Comprar un poco cada mes": dca(df),
    }
    d = df.iloc[200:]
    k = (1 - 0.001) / (1 + 0.001) * (1 - 0.0005) / (1 + 0.0005)
    bh = 100 * d["Close"].iloc[-1] / d["Open"].iloc[0] * k
    bh_dd = float(((d["Close"] / d["Close"].cummax()) - 1).min() * 100)
    res["Comprar todo el primer día y no tocar"] = {"final": round(float(bh), 1), "ops": 1, "aciertos": None,
                                                     "peor_caida": round(bh_dd)}
    return {"desde": d.index[0].strftime("%d/%m/%Y"), "resultados": res}


def main():
    todo = {}
    for s, n in ACTIVOS.items():
        try:
            todo[n] = comparar(s)
        except Exception as e:
            todo[n] = {"error": str(e)[:120]}
    print(json.dumps(todo, ensure_ascii=False, indent=1))
    ganadores = {}
    for n, v in todo.items():
        if "resultados" in v:
            g = max(v["resultados"].items(), key=lambda kv: kv[1]["final"])[0]
            ganadores[g] = ganadores.get(g, 0) + 1
    print("GANADORES:", json.dumps(ganadores, ensure_ascii=False))


if __name__ == "__main__":
    main()
