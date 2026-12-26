"""
Crea la web visual del bot (docs/index.html).

- Calcula estadísticas fáciles de entender de cada activo con datos reales.
- Prueba la estrategia del bot en los últimos 2 años (backtest).
- Junta todo con el estado del bot (dinero ficticio) en un único archivo.
- Los datos van CIFRADOS con tu contraseña (secreto PANEL_PASSWORD de GitHub):
  sin la contraseña la página no muestra nada.

Nada de esto es una recomendación de inversión. Nunca usa dinero real.
"""
import base64
import contextlib
import io
import json
import os
import secrets
from datetime import datetime

import numpy as np
import pandas as pd

import bot_paper_trading as bot
import bot_en_vivo as vivo

CARPETA = os.path.dirname(os.path.abspath(__file__))
ITERACIONES = 200_000


# -----------------------------------------------------------------------------
# Estadísticas
# -----------------------------------------------------------------------------
def precio_en(serie, fechas):
    """Precio del primer día disponible a partir de cada fecha (NaN si no hay)."""
    idx = serie.index.searchsorted(fechas)
    vals = np.full(len(fechas), np.nan)
    ok = idx < len(serie)
    vals[ok] = serie.values[idx[ok]]
    return vals


def cambio(serie, dias):
    objetivo = serie.index[-1] - pd.Timedelta(days=dias)
    antes = serie[serie.index <= objetivo]
    if antes.empty:
        return None
    return round((serie.iloc[-1] / antes.iloc[-1] - 1) * 100, 2)


def rsi(serie, n=14):
    d = serie.diff()
    sube = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    baja = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return float(100 - 100 / (1 + sube.iloc[-1] / baja.iloc[-1])) if baja.iloc[-1] > 0 else 100.0


def estadisticas(close):
    r = close.pct_change().dropna()
    fechas = close.index
    futuro = precio_en(close, fechas + pd.Timedelta(days=30))
    ok = ~np.isnan(futuro) & (fechas + pd.Timedelta(days=30) <= fechas[-1])
    cambio30 = futuro[ok] / close.values[ok] - 1
    anios = (fechas[-1] - fechas[0]).days / 365.25
    dias_por_anio = len(close) / anios if anios > 0 else 252
    vol = float(r.std() * np.sqrt(dias_por_anio) * 100)
    riesgo = "Bajo" if vol < 15 else "Medio" if vol < 35 else "Alto" if vol < 70 else "Muy alto"
    dd = float(((close / close.cummax()) - 1).min() * 100)
    return {
        "pct_dias_sube": round(float((r > 0).mean() * 100), 1),
        "mov_diario_tipico": round(float(r.abs().median() * 100), 2),
        "mejor_dia": round(float(r.max() * 100), 1),
        "peor_dia": round(float(r.min() * 100), 1),
        "prob_sube_30d": round(float((cambio30 > 0).mean() * 100), 1),
        "prob_sube_10_30d": round(float((cambio30 >= 0.10).mean() * 100), 1),
        "prob_baja_10_30d": round(float((cambio30 <= -0.10).mean() * 100), 1),
        "cambio_30d_medio": round(float(np.median(cambio30) * 100), 1),
        "volatilidad": round(vol, 1),
        "riesgo": riesgo,
        "peor_caida": round(dd, 1),
        "anios_datos": round(anios, 1),
    }


def idea(close):
    """Semáforo orientativo a partir de señales técnicas sencillas. NO es una recomendación."""
    sma50 = close.rolling(50).mean().iloc[-1]
    sma200 = close.rolling(200).mean().iloc[-1]
    ema9 = close.ewm(span=9, adjust=False).mean().iloc[-1]
    ema21 = close.ewm(span=21, adjust=False).mean().iloc[-1]
    p = close.iloc[-1]
    m30 = cambio(close, 30) or 0
    valor_rsi = rsi(close)
    puntos, razones = 0, []

    def regla(cond, si, no, peso=1):
        nonlocal puntos
        puntos += peso if cond else -peso
        razones.append({"ok": bool(cond), "texto": si if cond else no})

    regla(p > sma200, "El precio está por encima de su media de 200 días (tendencia de fondo alcista)",
          "El precio está por debajo de su media de 200 días (tendencia de fondo bajista)", 2)
    regla(p > sma50, "Por encima de su media de 50 días (tendencia de los últimos meses al alza)",
          "Por debajo de su media de 50 días (los últimos meses van a la baja)")
    regla(ema9 > ema21, "La media rápida va por encima de la lenta (lo que usa el bot para comprar)",
          "La media rápida va por debajo de la lenta (el bot no compraría)")
    regla(m30 > 0, f"Ha subido un {m30:.1f}% en el último mes".replace(".", ","), f"Ha bajado un {abs(m30):.1f}% en el último mes".replace(".", ","))
    if valor_rsi > 70:
        puntos -= 1
        razones.append({"ok": False, "texto": f"Ha subido muy rápido (RSI {valor_rsi:.0f}): a veces luego corrige"})
    elif valor_rsi < 30:
        razones.append({"ok": None, "texto": f"Ha caído muy rápido (RSI {valor_rsi:.0f}): puede rebotar o seguir cayendo"})
    else:
        razones.append({"ok": None, "texto": f"Ni muy caro ni muy barato a corto plazo (RSI {valor_rsi:.0f})"})
    nota = max(0, min(100, round((puntos + 6) / 11 * 100)))
    etiqueta = "Favorable" if nota >= 65 else "Neutral" if nota >= 40 else "Desfavorable"
    return {"nota": nota, "etiqueta": etiqueta, "razones": razones, "rsi": round(valor_rsi, 1)}


def backtest(df):
    cfg = dict(bot.CONFIG, CAPITAL_INICIAL=100.0)
    ind = bot.calcular_indicadores(df, cfg["EMA_RAPIDA"], cfg["EMA_LENTA"])
    curva, ops, _, com = bot.ejecutar_backtest(ind, cfg)
    m = bot.calcular_metricas(curva, ops, ind, cfg, com)
    semanal = curva.resample("W").last().dropna()
    bh = m["buy_hold"].resample("W").last().dropna()
    return {
        "bot_pct": round(m["pnl_pct"], 1), "bh_pct": round(m["buy_hold_pct"], 1),
        "n_ops": int(m["n_ops"]), "aciertos": round(m["win_rate"], 0),
        "dd_bot": round(m["max_dd"], 1), "dd_bh": round(m["buy_hold_dd"], 1),
        "fechas": [d.strftime("%d/%m/%y") for d in semanal.index],
        "curva_bot": [round(float(v), 2) for v in semanal.values],
        "curva_bh": [round(float(v), 2) for v in bh.reindex(semanal.index).ffill().values],
    }


def datos_activo(simbolo, nombre):
    with contextlib.redirect_stdout(io.StringIO()):
        df = bot.descargar_datos(simbolo, "5y", "1d")
    close = df["Close"]
    ultimo_anio = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    hace1 = cambio(close, 365)
    return {
        "simbolo": simbolo, "nombre": nombre,
        "precio": round(float(close.iloc[-1]), 6),
        "cambios": {"1 día": cambio(close, 1), "1 semana": cambio(close, 7),
                    "1 mes": cambio(close, 30), "1 año": hace1},
        "si_100_hace_1_anio": None if hace1 is None else round(100 * (1 + hace1 / 100), 2),
        "grafico": {"fechas": [d.strftime("%d/%m/%y") for d in ultimo_anio.index],
                    "precio": [round(float(v), 6) for v in ultimo_anio.values],
                    "ema9": [round(float(v), 6) for v in ema9.reindex(ultimo_anio.index).values],
                    "ema21": [round(float(v), 6) for v in ema21.reindex(ultimo_anio.index).values]},
        "stats": estadisticas(close),
        "idea": idea(close),
        "backtest": backtest(df[df.index >= df.index[-1] - pd.Timedelta(days=730)]),
    }


def datos_bot(est):
    ini = est["capital_inicial"]
    parte = ini / len(est["activos"])
    activos = []
    for a in est["activos"].values():
        v = vivo.valor_activo(a)
        activos.append({"nombre": a["nombre"], "precio": a["precio_actual"], "tendencia": a["tendencia"],
                        "comprado": a["unidades"] > 0, "precio_entrada": a["precio_entrada"] or None,
                        "fecha_entrada": a["fecha_entrada"], "valor": round(v, 2),
                        "resultado_pct": round((v / parte - 1) * 100, 2), "error": a["error"]})
    total = sum(vivo.valor_activo(a) for a in est["activos"].values())
    return {"inicio": est["inicio"], "ultima_revision": est["ultima_revision"],
            "proxima_revision": est["proxima_revision"], "capital_inicial": ini,
            "anadido": sum(x["cantidad"] for x in est.get("aportaciones", [])),
            "total": round(total, 2), "curva": est["curva"][-1500:], "activos": activos,
            "operaciones": est["operaciones"][-100:]}


def recoger_datos(est):
    activos = []
    for s, n in vivo.ACTIVOS.items():
        try:
            activos.append(datos_activo(s, n))
        except Exception as e:
            activos.append({"simbolo": s, "nombre": n, "error": str(e)[:150]})
    return {"generado": datetime.now().strftime("%d/%m/%Y %H:%M"), "bot": datos_bot(est),
            "activos": activos, "estrategia": {k: bot.CONFIG[k] for k in
            ("EMA_RAPIDA", "EMA_LENTA", "STOP_LOSS_PCT", "TAKE_PROFIT_PCT", "COMISION_PCT", "SLIPPAGE_PCT")}}


# -----------------------------------------------------------------------------
# Cifrado (AES-GCM + PBKDF2, igual que el que usa el navegador)
# -----------------------------------------------------------------------------
def limpiar(password):
    """Quita espacios/saltos de línea invisibles y unifica tildes, igual que la web."""
    import unicodedata
    return unicodedata.normalize("NFC", password).strip()


def sin_nan(x):
    """JSON no admite NaN/Infinito (la web no podría leerlo): los cambia por null."""
    if isinstance(x, float):
        return x if np.isfinite(x) else None
    if isinstance(x, dict):
        return {k: sin_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [sin_nan(v) for v in x]
    return x


def a_json(datos):
    return json.dumps(sin_nan(datos), ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def cifrar(texto, password, comprimir=False):
    import zlib
    password = limpiar(password)
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    sal, iv = secrets.token_bytes(16), secrets.token_bytes(12)
    clave = PBKDF2HMAC(hashes.SHA256(), 32, sal, ITERACIONES).derive(password.encode("utf-8"))
    claro = texto.encode("utf-8")
    if comprimir:
        claro = zlib.compress(claro, 9)
    ct = AESGCM(clave).encrypt(iv, claro, None)
    b = lambda x: base64.b64encode(x).decode()
    return {"sal": b(sal), "iv": b(iv), "datos": b(ct), "iter": ITERACIONES, "z": int(comprimir)}


def descifrar(paquete, password):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    d = lambda k: base64.b64decode(paquete[k])
    clave = PBKDF2HMAC(hashes.SHA256(), 32, d("sal"), paquete.get("iter", ITERACIONES)).derive(password.encode("utf-8"))
    claro = AESGCM(clave).decrypt(d("iv"), d("datos"), None)
    if paquete.get("z"):
        import zlib
        claro = zlib.decompress(claro)
    return claro.decode("utf-8")


def leer_buscador(password):
    ruta = os.path.join(CARPETA, "cache", "screener.cifrado")
    if not os.path.exists(ruta):
        return None
    with open(ruta, encoding="utf-8") as f:
        paquete = json.load(f)
    for p in (limpiar(password), password):
        try:
            return json.loads(descifrar(paquete, p))
        except Exception:
            pass
    return None


def euros_por_dolar():
    """Cuántos euros vale 1 dólar (para mostrar los precios en euros). None si falla."""
    try:
        import yfinance as yf
        c = yf.download("EURUSD=X", period="5d", progress=False, auto_adjust=True)["Close"].dropna()
        v = float(c.iloc[-1].item() if hasattr(c.iloc[-1], "item") else c.iloc[-1])
        return round(1 / v, 6) if 0.5 < v < 2 else None
    except Exception:
        return None


def generar(est, password):
    import extra
    datos = recoger_datos(est)
    buscador = leer_buscador(password)
    fichas = {}
    if buscador:
        info = extra.leer(password)
        for a in buscador["activos"]:
            fichas[a["s"]] = dict(a.pop("fx", {}), **info.get(a["s"], {}))
            a["ex"] = a["s"] in info          # ¿hay ya analistas/noticias?
    datos["buscador"] = buscador
    datos["fichas_v"] = str(int(datetime.now().timestamp()))
    datos["eur_por_usd"] = euros_por_dolar()
    import noticias_ia
    mundo = noticias_ia.leer(password)
    if mundo.get("eventos"):
        datos["mundo"] = {k: v for k, v in mundo.items() if k != "hist"}
    ruta_ac = os.path.join(CARPETA, "cache", "acierto.json")
    if os.path.exists(ruta_ac):
        with open(ruta_ac, encoding="utf-8") as f:
            datos["acierto"] = json.load(f)
    os.makedirs(os.path.join(CARPETA, "docs"), exist_ok=True)
    with open(os.path.join(CARPETA, "docs", "fichas.dat"), "w", encoding="utf-8") as f:
        json.dump(cifrar(a_json(fichas), password, comprimir=True), f)
    paquete = json.dumps(cifrar(a_json(datos), password, comprimir=True))
    with open(os.path.join(CARPETA, "plantilla_panel.html"), encoding="utf-8") as f:
        html = f.read().replace("__PAQUETE__", paquete.replace("<", "\\u003c"))
    with open(os.path.join(CARPETA, "docs", "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    return datos
