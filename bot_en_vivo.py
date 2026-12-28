"""
===============================================================================
 BOT DE PAPER TRADING EN VIVO (dinero ficticio) + PÁGINA WEB EN TU PC
===============================================================================
- Usa la misma estrategia que bot_paper_trading.py (cruce EMA 9/21 en velas
  diarias, Stop Loss 5%, Take Profit 15%, comisión 0,10% y spread 0,05%).
- Reparte un capital ficticio entre varios activos y los vigila con precios
  reales de Yahoo Finance cada pocos minutos.
- NUNCA usa dinero real ni se conecta a ningún broker.
- Abre una página en tu navegador: http://localhost:8000

Arranque: doble clic en "Iniciar bot.bat" (o: py bot_en_vivo.py)
Parar   : cerrar la ventana negra (o Ctrl+C). El progreso se guarda en
          estado_en_vivo.json y continúa donde lo dejó al volver a abrirlo.
Empezar de cero: borra el archivo estado_en_vivo.json.
===============================================================================
"""
import io
import json
import os
import contextlib
import threading
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import matplotlib
matplotlib.use("Agg")
import pandas as pd

import bot_paper_trading as bot

# =============================================================================
# CONFIGURACIÓN
# =============================================================================
ACTIVOS = {
    "BTC-USD": "Bitcoin",
    "ETH-USD": "Ethereum",
    "SOL-USD": "Solana",
    "DOGE-USD": "Dogecoin",
    "GC=F": "Oro",
    "SPY": "S&P 500",
}
CAPITAL_TOTAL = 10_000.0          # Dinero ficticio total, repartido a partes iguales
MINUTOS_ENTRE_REVISIONES = 15
PUERTO = 8000

CFG = bot.CONFIG
COMISION = CFG["COMISION_PCT"] / 100
SLIPPAGE = CFG["SLIPPAGE_PCT"] / 100
SL_PCT = CFG["STOP_LOSS_PCT"]
TP_PCT = CFG["TAKE_PROFIT_PCT"]

CARPETA = os.path.dirname(os.path.abspath(__file__))
ARCHIVO_ESTADO = os.path.join(CARPETA, "estado_en_vivo.json")
candado = threading.Lock()


# =============================================================================
# ESTADO (se guarda en disco)
# =============================================================================
def estado_inicial(capital=CAPITAL_TOTAL):
    parte = capital / len(ACTIVOS)
    return {
        "inicio": ahora_txt(),
        "id": time.time(),
        "capital_inicial": capital,
        "activos": {
            s: {"nombre": n, "efectivo": parte, "unidades": 0.0, "precio_entrada": 0.0,
                "coste_entrada": 0.0, "fecha_entrada": None, "ultima_vela": None,
                "precio_actual": None, "tendencia": None, "error": None}
            for s, n in ACTIVOS.items()
        },
        "operaciones": [],
        "curva": [],
        "ultima_revision": None,
        "proxima_revision": None,
    }


def anadir_dinero(est, cantidad, ejecucion=None):
    """
    Suma dinero ficticio sin reiniciar: se reparte a partes iguales entre los activos y se
    conservan operaciones, posiciones abiertas e historial. "capital_inicial" pasa a ser todo
    el dinero puesto, para que lo añadido no cuente como ganancia.
    `ejecucion` identifica el aviso de GitHub: si se repite el mismo, no se suma dos veces.
    """
    aportaciones = est.setdefault("aportaciones", [])
    if ejecucion and any(x.get("ejecucion") == ejecucion for x in aportaciones):
        return False
    for punto in est["curva"]:                      # Los puntos antiguos conservan su dinero puesto
        if len(punto) == 2:
            punto.append(est["capital_inicial"])
    for a in est["activos"].values():
        a["efectivo"] += cantidad / len(est["activos"])
    est["capital_inicial"] += cantidad
    aportaciones.append({"fecha": ahora_txt(), "cantidad": cantidad, "ejecucion": ejecucion})
    return True


def cargar_estado():
    if os.path.exists(ARCHIVO_ESTADO):
        with open(ARCHIVO_ESTADO, encoding="utf-8") as f:
            est = json.load(f)
        # Añade activos nuevos si se cambió la lista
        parte = est["capital_inicial"] / len(ACTIVOS)
        for s, n in ACTIVOS.items():
            est["activos"].setdefault(s, estado_inicial()["activos"][s] | {"efectivo": parte})
        return est
    return estado_inicial()


def guardar_estado(est):
    tmp = ARCHIVO_ESTADO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(est, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ARCHIVO_ESTADO)


def ahora_txt():
    return datetime.now().strftime("%d/%m/%Y %H:%M")


# =============================================================================
# OPERACIONES FICTICIAS
# =============================================================================
def comprar(est, s, precio):
    a = est["activos"][s]
    ejec = precio * (1 + SLIPPAGE)
    presupuesto = a["efectivo"]
    a["unidades"] = presupuesto / (ejec * (1 + COMISION))
    a["efectivo"] = 0.0
    a["precio_entrada"] = ejec
    a["coste_entrada"] = presupuesto
    a["fecha_entrada"] = ahora_txt()
    est["operaciones"].append({"fecha": ahora_txt(), "activo": a["nombre"], "tipo": "COMPRA",
                               "precio": ejec, "beneficio": None, "motivo": "Cruce alcista EMA"})


def vender(est, s, precio, motivo):
    a = est["activos"][s]
    ejec = precio * (1 - SLIPPAGE)
    neto = a["unidades"] * ejec * (1 - COMISION)
    beneficio = neto - a["coste_entrada"]
    a["efectivo"] += neto      # Puede haber dinero añadido mientras estaba comprado
    est["operaciones"].append({"fecha": ahora_txt(), "activo": a["nombre"], "tipo": "VENTA",
                               "precio": ejec, "beneficio": round(beneficio, 2),
                               "rentabilidad_pct": round(beneficio / a["coste_entrada"] * 100, 2),
                               "motivo": motivo})
    a.update(unidades=0.0, precio_entrada=0.0, coste_entrada=0.0, fecha_entrada=None)


def revisar_activo(est, s):
    a = est["activos"][s]
    with contextlib.redirect_stdout(io.StringIO()):
        df = bot.descargar_datos(s, "6mo", "1d")
    precio = float(df["Close"].iloc[-1])           # Último precio disponible
    a["precio_actual"] = precio

    # 1) Stop Loss / Take Profit con el precio actual
    if a["unidades"] > 0:
        e = a["precio_entrada"]
        if SL_PCT and precio <= e * (1 - SL_PCT / 100):
            vender(est, s, precio, "Stop Loss")
        elif TP_PCT and precio >= e * (1 + TP_PCT / 100):
            vender(est, s, precio, "Take Profit")

    # 2) Señal EMA solo con velas diarias YA CERRADAS
    hoy = datetime.now(timezone.utc).date()
    cerradas = df[[d.date() < hoy for d in df.index]]
    ind = bot.calcular_indicadores(cerradas, CFG["EMA_RAPIDA"], CFG["EMA_LENTA"])
    a["tendencia"] = "Alcista" if ind["EMA_R"].iloc[-1] > ind["EMA_L"].iloc[-1] else "Bajista"
    vela = str(ind.index[-1].date())
    if vela != a["ultima_vela"]:                    # Solo una decisión por vela nueva
        a["ultima_vela"] = vela
        señal = int(ind["SEÑAL"].iloc[-1])
        if señal == 1 and a["unidades"] == 0:
            comprar(est, s, precio)
        elif señal == -1 and a["unidades"] > 0:
            vender(est, s, precio, "Cruce bajista EMA")
    a["error"] = None


def valor_activo(a):
    p = a["precio_actual"] or a["precio_entrada"] or 0
    return a["efectivo"] + a["unidades"] * p


def reiniciar(capital):
    """Empieza de cero con la cantidad ficticia que elija el usuario."""
    with candado:
        guardar_estado(estado_inicial(capital))
    print(f"[{ahora_txt()}] Reiniciado con {capital:,.2f} ficticios.")
    threading.Thread(target=ciclo, daemon=True).start()


ciclo_candado = threading.Lock()


def ciclo():
    with ciclo_candado:
        _ciclo()


def anotar_curva(est, total):
    """Un punto por cada tramo de 4 horas (el último se actualiza), para que el gráfico
    abarque más de un año aunque se revise cada 15 minutos."""
    punto = [ahora_txt(), round(total, 2), est["capital_inicial"]]   # fecha, valor, dinero puesto

    def tramo(p):
        return p[0][:10], int(p[0][11:13]) // 4, p[2] if len(p) > 2 else None

    if len(est["curva"]) > 1 and tramo(est["curva"][-1]) == tramo(punto):
        est["curva"][-1] = punto
    else:
        est["curva"].append(punto)


def _ciclo():
    with candado:
        est = cargar_estado()
    for s in ACTIVOS:
        try:
            revisar_activo(est, s)
        except Exception as e:
            est["activos"][s]["error"] = str(e)[:120]
    total = sum(valor_activo(a) for a in est["activos"].values())
    anotar_curva(est, total)
    est["curva"] = est["curva"][-3000:]
    est["ultima_revision"] = ahora_txt()
    est["proxima_revision"] = datetime.fromtimestamp(
        time.time() + MINUTOS_ENTRE_REVISIONES * 60).strftime("%H:%M")
    with candado:
        # Si mientras tanto se reinició desde la web, no pisamos el nuevo estado
        actual = cargar_estado()
        if actual.get("id") != est.get("id"):
            return
        guardar_estado(est)
    print(f"[{ahora_txt()}] Revisión hecha. Valor total ficticio: {total:,.2f}")


# =============================================================================
# PÁGINA WEB
# =============================================================================
def fmt(x, d=2):
    return "-" if x is None else f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def grafico_svg(curva, inicial):
    if len(curva) < 2:
        return "<p class='gris'>El gráfico aparecerá tras unas cuantas revisiones.</p>"
    puesto = [c[2] if len(c) > 2 else inicial for c in curva]
    curva = [c[1] for c in curva]
    vals = curva + puesto
    lo, hi = min(vals), max(vals)
    hi = hi if hi > lo else lo + 1
    W, H = 900, 220
    def puntos(serie):
        return " ".join(f"{i / (len(serie) - 1) * W:.1f},{H - (v - lo) / (hi - lo) * H:.1f}"
                        for i, v in enumerate(serie))
    return (f"<svg viewBox='0 0 {W} {H}' preserveAspectRatio='none' style='width:100%;height:220px'>"
            f"<polyline points='{puntos(puesto)}' fill='none' stroke='#999' stroke-dasharray='4'/>"
            f"<polyline points='{puntos(curva)}' fill='none' stroke='#7c3aed' stroke-width='2'/></svg>"
            f"<p class='gris'>Línea discontinua = dinero inicial. Mín {fmt(lo)} · Máx {fmt(hi)}</p>")


def pagina():
    with candado:
        est = cargar_estado()
    ini = est["capital_inicial"]
    total = sum(valor_activo(a) for a in est["activos"].values())
    pnl = total - ini
    color = "verde" if pnl >= 0 else "rojo"
    filas = ""
    parte = ini / len(est["activos"])
    for a in est["activos"].values():
        v = valor_activo(a)
        r = (v / parte - 1) * 100
        if a["error"]:
            estado = f"<span class='rojo'>Error: {a['error']}</span>"
        elif a["precio_actual"] is None:
            estado = "<span class='gris'>Descargando precios... (tarda unos segundos, la página se actualiza sola)</span>"
        elif a["unidades"] > 0:
            estado = f"<b>Comprado</b> a {fmt(a['precio_entrada'], 4)} ({a['fecha_entrada']})"
        else:
            estado = "En efectivo, esperando señal de compra"
        tend = a["tendencia"] or "-"
        filas += (f"<tr><td><b>{a['nombre']}</b></td><td>{fmt(a['precio_actual'], 4)}</td>"
                  f"<td>{tend}</td><td>{estado}</td><td>{fmt(v)}</td>"
                  f"<td class='{'verde' if r >= 0 else 'rojo'}'>{r:+.2f}%</td></tr>")
    ops = ""
    for o in reversed(est["operaciones"][-50:]):
        b = o.get("beneficio")
        btxt = "" if b is None else f"<span class='{'verde' if b >= 0 else 'rojo'}'>{fmt(b)} ({o['rentabilidad_pct']:+.2f}%)</span>"
        ops += (f"<tr><td>{o['fecha']}</td><td>{o['activo']}</td><td>{o['tipo']}</td>"
                f"<td>{fmt(o['precio'], 4)}</td><td>{btxt}</td><td>{o['motivo']}</td></tr>")
    if not ops:
        ops = "<tr><td colspan='6' class='gris'>Todavía no ha hecho ninguna operación. El bot solo compra cuando la media rápida cruza por encima de la lenta, y eso puede tardar días.</td></tr>"

    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="{15 if any(a['precio_actual'] is None for a in est['activos'].values()) else 60}"><title>Mi bot de paper trading</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:1000px;margin:20px auto;padding:0 16px;background:#f6f6f8;color:#222}}
.caja{{background:#fff;border-radius:12px;padding:18px 20px;margin-bottom:16px;box-shadow:0 1px 3px #0001}}
h1{{margin:0 0 4px}} table{{width:100%;border-collapse:collapse;font-size:14px}}
td,th{{padding:8px 6px;border-bottom:1px solid #eee;text-align:left}} th{{color:#666;font-weight:600}}
.grande{{font-size:34px;font-weight:700}} .verde{{color:#15803d}} .rojo{{color:#b91c1c}} .gris{{color:#777;font-size:13px}}
.aviso{{background:#fff7d6;border-radius:8px;padding:8px 12px;font-size:13px}}
</style></head><body>
<div class="caja"><h1>🤖 Mi bot de paper trading</h1>
<div class="aviso">Dinero <b>ficticio</b>. No usa dinero real ni está conectado a ningún broker.</div>
<p class="gris">Empezó el {est['inicio']} · Última revisión: {est['ultima_revision'] or '-'} · Próxima: {est['proxima_revision'] or '-'} · La página se actualiza sola cada minuto.</p>
<div class="grande">{fmt(total)} <span class="{color}" style="font-size:22px">{pnl:+,.2f} ({pnl / ini * 100:+.2f}%)</span></div>
<p class="gris">Dinero inicial: {fmt(ini)}, repartido a partes iguales entre {len(est['activos'])} activos.</p></div>
<div class="caja"><h3>Empezar de cero con otra cantidad</h3>
<form method="post" action="/reiniciar" onsubmit="return confirm('Se borrará todo lo que lleva el bot y empezará de cero con esta cantidad ficticia. ¿Seguro?')">
<input name="capital" type="number" min="10" step="any" value="{ini:.0f}" style="font-size:16px;padding:6px;width:160px" required>
<button style="font-size:16px;padding:6px 14px;cursor:pointer">Empezar de cero</button>
<span class="gris">Dinero ficticio, se reparte a partes iguales entre los activos.</span></form></div>
<div class="caja"><h3>Evolución del dinero</h3>{grafico_svg(est['curva'], ini)}</div>
<div class="caja"><h3>Activos</h3><table><tr><th>Activo</th><th>Precio</th><th>Tendencia</th><th>Estado</th><th>Valor</th><th>Resultado</th></tr>{filas}</table></div>
<div class="caja"><h3>Últimas operaciones</h3><table><tr><th>Fecha</th><th>Activo</th><th>Tipo</th><th>Precio</th><th>Beneficio</th><th>Motivo</th></tr>{ops}</table></div>
</body></html>"""


class Manejador(BaseHTTPRequestHandler):
    def do_GET(self):
        cuerpo = pagina().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_POST(self):
        if self.path == "/reiniciar":
            from urllib.parse import parse_qs
            n = int(self.headers.get("Content-Length", 0))
            datos = parse_qs(self.rfile.read(n).decode("utf-8"))
            try:
                capital = float(datos.get("capital", ["0"])[0].replace(",", "."))
                if capital > 0:
                    reiniciar(capital)
            except ValueError:
                pass
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def log_message(self, *a):
        pass


def main():
    print("=" * 60)
    print(" BOT DE PAPER TRADING EN VIVO (dinero ficticio)")
    print(f" Página web: http://localhost:{PUERTO}")
    print(" No cierres esta ventana mientras quieras que el bot funcione.")
    print("=" * 60)
    servidor = ThreadingHTTPServer(("127.0.0.1", PUERTO), Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    ciclo()
    webbrowser.open(f"http://localhost:{PUERTO}")
    while True:
        time.sleep(MINUTOS_ENTRE_REVISIONES * 60)
        try:
            ciclo()
        except Exception as e:
            print("Error en la revisión:", e)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nBot detenido. El progreso está guardado.")
