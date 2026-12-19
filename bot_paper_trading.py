"""
===============================================================================
 BOT DE PAPER TRADING - FASE 1: BACKTEST CON DINERO VIRTUAL
===============================================================================
Estrategia : Cruce de medias móviles exponenciales (EMA rápida vs EMA lenta)
Mercado    : Cualquier activo de Yahoo Finance (BTC-USD, AAPL, SPY, EURUSD=X...)
Modo       : Solo largos (compra -> venta). Nunca se usa dinero real.

Flujo del programa:
    1. descargar_datos()      -> velas OHLCV de Yahoo Finance
    2. calcular_indicadores() -> EMAs y señales de cruce (el "cerebro")
    3. ejecutar_backtest()    -> simulador de cartera vela a vela
    4. calcular_metricas()    -> resumen de resultados
    5. imprimir_reporte() + graficar_resultados() + guardar CSV

Reglas anti look-ahead bias que sigue este script:
    - La señal se calcula con el CIERRE de la vela t (dato ya conocido).
    - La orden se ejecuta en la APERTURA de la vela t+1 (el siguiente precio
      real al que podrías haber operado). Nunca al cierre de la misma vela.
    - Stop Loss y Take Profit se revisan con el máximo/mínimo de cada vela
      DESPUÉS de haber entrado. Si en una misma vela se tocan ambos, se asume
      lo peor (el Stop Loss), porque con velas no sabemos qué ocurrió antes.

Uso:
    pip install yfinance pandas numpy matplotlib
    python bot_paper_trading.py
===============================================================================
"""

import sys

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

# =============================================================================
# 1. CONFIGURACIÓN (lo único que necesitas tocar para hacer pruebas)
# =============================================================================
CONFIG = {
    # --- Mercado ---
    "ACTIVO": "BTC-USD",        # Ej: "BTC-USD", "ETH-USD", "AAPL", "SPY"
    "TEMPORALIDAD": "1d",       # "1d" = velas diarias, "1h" = velas de 1 hora
    "PERIODO": "3y",            # Historia a descargar: "6mo", "1y", "2y", "5y", "max"
    #   Límites de Yahoo: velas "1h" solo hasta ~730 días ("2y"),
    #   velas "15m"/"5m" solo 60 días, velas "1m" solo 7 días.

    # --- Dinero virtual ---
    "CAPITAL_INICIAL": 10_000.0,  # Dinero imaginario con el que empiezas
    "FRACCION_POR_OPERACION": 1.0,  # 1.0 = invierte el 100% del efectivo; 0.5 = la mitad

    # --- Costes realistas ---
    "COMISION_PCT": 0.10,       # Comisión por operación en % (0.10% = típico en exchanges cripto)
    "SLIPPAGE_PCT": 0.05,       # Deslizamiento en %: pagas un poco más al comprar y recibes
                                # un poco menos al vender. Pon 0 para desactivarlo.

    # --- Estrategia ---
    "EMA_RAPIDA": 9,
    "EMA_LENTA": 21,

    # --- Gestión de riesgo (pon None para desactivar cada uno) ---
    "STOP_LOSS_PCT": 5.0,       # Vende si el precio cae un 5% desde tu precio de entrada
    "TAKE_PROFIT_PCT": 15.0,    # Vende si el precio sube un 15% desde tu precio de entrada

    # --- Salidas ---
    "GUARDAR_CSV": True,        # Guarda el registro de operaciones en un CSV
    "GUARDAR_GRAFICO": True,    # Guarda el gráfico en PNG además de mostrarlo
}


# =============================================================================
# 2. DATOS DE MERCADO
# =============================================================================
def descargar_datos(activo: str, periodo: str, temporalidad: str) -> pd.DataFrame:
    """Descarga velas OHLCV de Yahoo Finance y las deja limpias.

    Devuelve un DataFrame con columnas: Open, High, Low, Close, Volume
    e índice de fechas ordenado de más antiguo a más reciente.
    """
    print(f"Descargando {activo} | velas {temporalidad} | periodo {periodo}...")
    df = yf.download(
        activo,
        period=periodo,
        interval=temporalidad,
        auto_adjust=True,   # Ajusta por dividendos/splits (importante en acciones)
        progress=False,
    )

    if df is None or df.empty:
        raise ValueError(
            f"No se han recibido datos para '{activo}'. Revisa el símbolo, tu conexión "
            f"y que el periodo sea compatible con la temporalidad (ej. 1h máx. 2y)."
        )

    # Las versiones recientes de yfinance devuelven columnas con dos niveles
    # (Precio, Ticker). Nos quedamos solo con el nombre del precio.
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    df = df.dropna(subset=["Open", "High", "Low", "Close"])  # Quita velas vacías
    df = df[~df.index.duplicated(keep="first")].sort_index()
    print(f"  {len(df)} velas desde {df.index[0]} hasta {df.index[-1]}")
    return df


# =============================================================================
# 3. ESTRATEGIA (el "cerebro")
# =============================================================================
def calcular_indicadores(df: pd.DataFrame, ema_rapida: int, ema_lenta: int) -> pd.DataFrame:
    """Añade las EMAs y las señales de cruce al DataFrame.

    EMA_t = alpha * Precio_t + (1 - alpha) * EMA_{t-1},   alpha = 2 / (N + 1)

    - Señal de COMPRA  (+1): la EMA rápida cruza POR ENCIMA de la lenta.
    - Señal de VENTA   (-1): la EMA rápida cruza POR DEBAJO de la lenta.

    Importante: las EMAs solo usan precios pasados y presentes (ewm es causal),
    así que la señal de la vela t se conoce al cierre de t. Se ejecutará en t+1.
    """
    if ema_rapida >= ema_lenta:
        raise ValueError("La EMA rápida debe tener menos periodos que la lenta.")

    df = df.copy()
    df["EMA_R"] = df["Close"].ewm(span=ema_rapida, adjust=False).mean()
    df["EMA_L"] = df["Close"].ewm(span=ema_lenta, adjust=False).mean()

    encima_ahora = df["EMA_R"] > df["EMA_L"]
    encima_antes = encima_ahora.shift(1, fill_value=False)

    df["SEÑAL"] = 0
    df.loc[encima_ahora & ~encima_antes, "SEÑAL"] = 1    # Cruce alcista
    df.loc[~encima_ahora & encima_antes, "SEÑAL"] = -1   # Cruce bajista

    # Periodo de calentamiento: las primeras velas tienen EMAs poco fiables
    # (aún no hay historia suficiente), así que anulamos sus señales.
    df.iloc[:ema_lenta, df.columns.get_loc("SEÑAL")] = 0
    return df


# =============================================================================
# 4. SIMULADOR DE CARTERA (dinero ficticio)
# =============================================================================
class Cartera:
    """Cartera virtual: guarda el efectivo, la posición abierta y las operaciones."""

    def __init__(self, capital: float, comision_pct: float, slippage_pct: float):
        self.efectivo = capital
        self.comision = comision_pct / 100
        self.slippage = slippage_pct / 100
        self.unidades = 0.0          # Cantidad del activo que tenemos
        self.precio_entrada = 0.0    # Precio real pagado (con slippage)
        self.fecha_entrada = None
        self.coste_entrada = 0.0     # Dinero total gastado en la compra (incl. comisión)
        self.comisiones_totales = 0.0
        self.operaciones = []        # Lista de operaciones cerradas

    @property
    def en_posicion(self) -> bool:
        return self.unidades > 0

    def comprar(self, fecha, precio_mercado: float, fraccion: float) -> float:
        """Compra usando una fracción del efectivo. Devuelve el precio de ejecución."""
        precio_ejec = precio_mercado * (1 + self.slippage)   # Pagas algo más
        presupuesto = self.efectivo * fraccion
        # Repartimos el presupuesto para que alcance para el activo + su comisión
        self.unidades = presupuesto / (precio_ejec * (1 + self.comision))
        comision = self.unidades * precio_ejec * self.comision

        self.efectivo -= presupuesto
        self.comisiones_totales += comision
        self.precio_entrada = precio_ejec
        self.fecha_entrada = fecha
        self.coste_entrada = presupuesto
        return precio_ejec

    def vender(self, fecha, precio_mercado: float, motivo: str) -> float:
        """Vende toda la posición y registra la operación. Devuelve el precio de ejecución."""
        precio_ejec = precio_mercado * (1 - self.slippage)   # Recibes algo menos
        bruto = self.unidades * precio_ejec
        comision = bruto * self.comision
        neto = bruto - comision

        self.efectivo += neto
        self.comisiones_totales += comision
        beneficio = neto - self.coste_entrada

        self.operaciones.append({
            "fecha_entrada": self.fecha_entrada,
            "precio_entrada": round(self.precio_entrada, 6),
            "fecha_salida": fecha,
            "precio_salida": round(precio_ejec, 6),
            "unidades": self.unidades,
            "beneficio": round(beneficio, 2),
            "rentabilidad_pct": round(beneficio / self.coste_entrada * 100, 3),
            "motivo_salida": motivo,
        })

        self.unidades = 0.0
        self.precio_entrada = 0.0
        self.fecha_entrada = None
        self.coste_entrada = 0.0
        return precio_ejec

    def valor_total(self, precio_actual: float) -> float:
        """Efectivo + valor de mercado de la posición abierta."""
        return self.efectivo + self.unidades * precio_actual


def ejecutar_backtest(df: pd.DataFrame, cfg: dict):
    """Recorre las velas una a una, como si el tiempo avanzara de verdad.

    En cada vela i el orden de los eventos es:
      a) Se ejecuta la orden pendiente (decidida al cierre de la vela anterior)
         al precio de APERTURA de esta vela.
      b) Si hay posición abierta, se comprueba si el precio tocó el Stop Loss
         o el Take Profit durante esta vela (usando High y Low).
      c) Al CIERRE de la vela se lee la señal y, si procede, se deja una orden
         pendiente para la apertura de la vela siguiente.
      d) Se anota el valor total de la cartera (curva de capital).

    Devuelve: (curva_capital: pd.Series, operaciones: pd.DataFrame, marcas: list)
    """
    cartera = Cartera(cfg["CAPITAL_INICIAL"], cfg["COMISION_PCT"], cfg["SLIPPAGE_PCT"])
    sl_pct = cfg["STOP_LOSS_PCT"]
    tp_pct = cfg["TAKE_PROFIT_PCT"]

    orden_pendiente = None   # "COMPRA", "VENTA" o None
    curva = []
    marcas = []              # Para el gráfico: (fecha, precio, tipo)

    for i in range(len(df)):
        fecha = df.index[i]
        o, h, l, c = df["Open"].iloc[i], df["High"].iloc[i], df["Low"].iloc[i], df["Close"].iloc[i]

        # --- a) Ejecutar la orden decidida en la vela anterior, a la apertura ---
        if orden_pendiente == "COMPRA" and not cartera.en_posicion:
            p = cartera.comprar(fecha, o, cfg["FRACCION_POR_OPERACION"])
            marcas.append((fecha, p, "COMPRA"))
        elif orden_pendiente == "VENTA" and cartera.en_posicion:
            p = cartera.vender(fecha, o, "Señal (cruce bajista)")
            marcas.append((fecha, p, "VENTA"))
        orden_pendiente = None

        # --- b) Gestión de riesgo dentro de la vela ---
        if cartera.en_posicion:
            entrada = cartera.precio_entrada
            sl = entrada * (1 - sl_pct / 100) if sl_pct else None
            tp = entrada * (1 + tp_pct / 100) if tp_pct else None

            precio_salida, motivo = None, None
            # Si la vela ABRE ya más allá del nivel (hueco/gap), salimos a la apertura.
            if sl is not None and o <= sl:
                precio_salida, motivo = o, "Stop Loss (gap)"
            elif tp is not None and o >= tp:
                precio_salida, motivo = o, "Take Profit (gap)"
            # Si se tocan ambos en la misma vela, asumimos lo peor: el Stop Loss.
            elif sl is not None and l <= sl:
                precio_salida, motivo = sl, "Stop Loss"
            elif tp is not None and h >= tp:
                precio_salida, motivo = tp, "Take Profit"

            if precio_salida is not None:
                p = cartera.vender(fecha, precio_salida, motivo)
                marcas.append((fecha, p, "SL" if "Stop" in motivo else "TP"))

        # --- c) Leer la señal al cierre -> orden para la siguiente apertura ---
        señal = df["SEÑAL"].iloc[i]
        if señal == 1 and not cartera.en_posicion:
            orden_pendiente = "COMPRA"
        elif señal == -1 and cartera.en_posicion:
            orden_pendiente = "VENTA"

        # --- d) Valor de la cartera al cierre de la vela ---
        curva.append(cartera.valor_total(c))

    # Si al final queda una posición abierta, la cerramos al último cierre
    # para poder medir el resultado (en la vida real seguiría abierta).
    if cartera.en_posicion:
        fecha, c = df.index[-1], df["Close"].iloc[-1]
        p = cartera.vender(fecha, c, "Cierre fin del backtest")
        marcas.append((fecha, p, "VENTA"))
        curva[-1] = cartera.efectivo

    curva_capital = pd.Series(curva, index=df.index, name="Capital")
    operaciones = pd.DataFrame(cartera.operaciones)
    return curva_capital, operaciones, marcas, cartera.comisiones_totales


# =============================================================================
# 5. MÉTRICAS Y REPORTE
# =============================================================================
def calcular_max_drawdown(curva: pd.Series):
    """Peor caída (en %) desde un máximo previo de la curva de capital."""
    maximo_acumulado = curva.cummax()
    drawdown = (curva - maximo_acumulado) / maximo_acumulado * 100
    return drawdown.min(), drawdown


def calcular_metricas(curva: pd.Series, ops: pd.DataFrame, df: pd.DataFrame,
                      cfg: dict, comisiones: float) -> dict:
    inicial = cfg["CAPITAL_INICIAL"]
    final = curva.iloc[-1]
    max_dd, serie_dd = calcular_max_drawdown(curva)

    n_ops = len(ops)
    ganadoras = int((ops["beneficio"] > 0).sum()) if n_ops else 0
    perdedoras = n_ops - ganadoras
    beneficio_bruto = ops.loc[ops["beneficio"] > 0, "beneficio"].sum() if n_ops else 0.0
    perdida_bruta = -ops.loc[ops["beneficio"] <= 0, "beneficio"].sum() if n_ops else 0.0

    # Referencia: ¿qué habría pasado comprando el primer día y no tocando nada?
    # (Se aplican las mismas comisiones y slippage de entrada y salida.)
    k = (1 - cfg["COMISION_PCT"] / 100) / (1 + cfg["COMISION_PCT"] / 100)
    s = (1 - cfg["SLIPPAGE_PCT"] / 100) / (1 + cfg["SLIPPAGE_PCT"] / 100)
    buy_hold = inicial * df["Close"] / df["Open"].iloc[0] * k * s

    return {
        "inicial": inicial,
        "final": final,
        "pnl": final - inicial,
        "pnl_pct": (final / inicial - 1) * 100,
        "n_ops": n_ops,
        "ganadoras": ganadoras,
        "perdedoras": perdedoras,
        "win_rate": ganadoras / n_ops * 100 if n_ops else 0.0,
        "profit_factor": beneficio_bruto / perdida_bruta if perdida_bruta > 0 else float("inf"),
        "media_ganadora": ops.loc[ops["beneficio"] > 0, "beneficio"].mean() if ganadoras else 0.0,
        "media_perdedora": ops.loc[ops["beneficio"] <= 0, "beneficio"].mean() if perdedoras else 0.0,
        "max_dd": max_dd,
        "serie_dd": serie_dd,
        "comisiones": comisiones,
        "buy_hold": buy_hold,
        "buy_hold_pct": (buy_hold.iloc[-1] / inicial - 1) * 100,
        "buy_hold_dd": calcular_max_drawdown(buy_hold)[0],
    }


def imprimir_reporte(m: dict, ops: pd.DataFrame, cfg: dict) -> None:
    linea = "=" * 60
    signo = "+" if m["pnl"] >= 0 else ""
    print("\n" + linea)
    print(f" RESULTADO DEL BACKTEST: {cfg['ACTIVO']} ({cfg['TEMPORALIDAD']}, {cfg['PERIODO']})")
    print(f" Estrategia: EMA {cfg['EMA_RAPIDA']} / EMA {cfg['EMA_LENTA']} | "
          f"SL {cfg['STOP_LOSS_PCT']}% | TP {cfg['TAKE_PROFIT_PCT']}%")
    print(linea)
    print(f" Capital inicial        : {m['inicial']:>14,.2f}")
    print(f" Capital final          : {m['final']:>14,.2f}")
    print(f" Ganancia / pérdida neta: {signo}{m['pnl']:>13,.2f}  ({signo}{m['pnl_pct']:.2f}%)")
    print(f" Comisiones+fees pagados: {m['comisiones']:>14,.2f}")
    print("-" * 60)
    print(f" Operaciones totales    : {m['n_ops']:>14}")
    print(f"   Ganadoras            : {m['ganadoras']:>14}")
    print(f"   Perdedoras           : {m['perdedoras']:>14}")
    print(f" Win rate               : {m['win_rate']:>13.1f}%")
    pf = "∞" if m["profit_factor"] == float("inf") else f"{m['profit_factor']:.2f}"
    print(f" Profit factor          : {pf:>14}   (>1 = gana más de lo que pierde)")
    print(f" Ganancia media / op.   : {m['media_ganadora']:>14,.2f}")
    print(f" Pérdida media / op.    : {m['media_perdedora']:>14,.2f}")
    print(f" Máximo drawdown        : {m['max_dd']:>13.2f}%")
    print("-" * 60)
    print(f" Comprar y mantener     : {m['buy_hold_pct']:>+13.2f}%  "
          f"(drawdown {m['buy_hold_dd']:.2f}%)")
    veredicto = "MEJOR" if m["pnl_pct"] > m["buy_hold_pct"] else "PEOR"
    print(f" La estrategia lo hizo {veredicto} que simplemente comprar y mantener.")
    print(linea)

    if len(ops):
        print("\n Motivos de salida:")
        for motivo, n in ops["motivo_salida"].value_counts().items():
            print(f"   {motivo:<28}: {n}")
        print("\n Últimas 5 operaciones:")
        cols = ["fecha_entrada", "precio_entrada", "fecha_salida",
                "precio_salida", "beneficio", "rentabilidad_pct", "motivo_salida"]
        print(ops[cols].tail(5).to_string(index=False))
    print()


def graficar_resultados(df: pd.DataFrame, curva: pd.Series, marcas: list,
                        m: dict, cfg: dict) -> None:
    """Tres paneles: precio con EMAs y operaciones, curva de capital y drawdown."""
    fig, (ax1, ax2, ax3) = plt.subplots(
        3, 1, figsize=(14, 10), sharex=True,
        gridspec_kw={"height_ratios": [3, 3, 1.3]},
    )
    estilos = {
        "COMPRA": dict(marker="^", color="green", label="Compra"),
        "VENTA": dict(marker="v", color="red", label="Venta (señal)"),
        "SL": dict(marker="X", color="black", label="Stop Loss"),
        "TP": dict(marker="*", color="gold", label="Take Profit"),
    }

    # --- Panel 1: precio + EMAs + operaciones ---
    ax1.plot(df.index, df["Close"], color="gray", lw=1, label="Precio")
    ax1.plot(df.index, df["EMA_R"], color="tab:blue", lw=1, label=f"EMA {cfg['EMA_RAPIDA']}")
    ax1.plot(df.index, df["EMA_L"], color="tab:orange", lw=1, label=f"EMA {cfg['EMA_LENTA']}")
    for tipo, est in estilos.items():
        pts = [(f, p) for f, p, t in marcas if t == tipo]
        if pts:
            f, p = zip(*pts)
            ax1.scatter(f, p, s=70, zorder=5, edgecolors="k", linewidths=0.5,
                        marker=est["marker"], color=est["color"], label=est["label"])
    ax1.set_title(f"{cfg['ACTIVO']} - Precio, medias y operaciones del bot")
    ax1.legend(loc="upper left", fontsize=8)
    ax1.grid(alpha=0.3)

    # --- Panel 2: evolución del dinero virtual ---
    ax2.plot(curva.index, curva, color="tab:purple", lw=1.5, label="Estrategia")
    ax2.plot(m["buy_hold"].index, m["buy_hold"], color="gray", lw=1, ls="--",
             label="Comprar y mantener")
    ax2.axhline(cfg["CAPITAL_INICIAL"], color="k", lw=0.8, ls=":")
    for tipo, est in estilos.items():
        fechas = [f for f, _, t in marcas if t == tipo]
        if fechas:
            ax2.scatter(fechas, curva.loc[fechas], s=40, zorder=5, edgecolors="k",
                        linewidths=0.5, marker=est["marker"], color=est["color"])
    ax2.set_title(f"Dinero virtual: {m['inicial']:,.0f} -> {m['final']:,.2f} "
                  f"({m['pnl_pct']:+.2f}%)")
    ax2.set_ylabel("Capital")
    ax2.legend(loc="upper left", fontsize=8)
    ax2.grid(alpha=0.3)

    # --- Panel 3: drawdown ---
    ax3.fill_between(m["serie_dd"].index, m["serie_dd"], 0, color="red", alpha=0.3)
    ax3.set_title(f"Drawdown (máximo {m['max_dd']:.2f}%)")
    ax3.set_ylabel("%")
    ax3.grid(alpha=0.3)

    plt.tight_layout()
    if cfg["GUARDAR_GRAFICO"]:
        nombre = f"backtest_{cfg['ACTIVO']}_{cfg['TEMPORALIDAD']}.png"
        plt.savefig(nombre, dpi=120)
        print(f"Gráfico guardado en {nombre}")
    plt.show()


# =============================================================================
# 6. PROGRAMA PRINCIPAL
# =============================================================================
def main(cfg: dict = CONFIG, df: pd.DataFrame = None) -> dict:
    # Puedes pasar tu propio DataFrame (por ejemplo, leído de un CSV) en `df`.
    if df is None:
        df = descargar_datos(cfg["ACTIVO"], cfg["PERIODO"], cfg["TEMPORALIDAD"])
    if len(df) <= cfg["EMA_LENTA"] + 1:
        raise ValueError("Muy pocas velas para la EMA lenta. Aumenta el PERIODO.")

    df = calcular_indicadores(df, cfg["EMA_RAPIDA"], cfg["EMA_LENTA"])
    curva, ops, marcas, comisiones = ejecutar_backtest(df, cfg)
    m = calcular_metricas(curva, ops, df, cfg, comisiones)
    imprimir_reporte(m, ops, cfg)

    if cfg["GUARDAR_CSV"] and len(ops):
        nombre = f"operaciones_{cfg['ACTIVO']}_{cfg['TEMPORALIDAD']}.csv"
        ops.to_csv(nombre, index=False)
        print(f"Registro de operaciones guardado en {nombre}")

    graficar_resultados(df, curva, marcas, m, cfg)
    return m


if __name__ == "__main__":
    try:
        main()
    except ValueError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
