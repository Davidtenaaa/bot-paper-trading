import json, yfinance as yf
for s in ["AAPL", "SAN.MC", "BTC-USD"]:
    t = yf.Ticker(s)
    print("=====", s)
    for nombre, f in [("targets", t.get_analyst_price_targets), ("recsum", t.get_recommendations_summary),
                      ("news", lambda: t.get_news(count=3))]:
        try:
            v = f()
            txt = v.to_json() if hasattr(v, "to_json") else json.dumps(v, default=str)
            print(nombre, "->", txt[:1500])
        except Exception as e:
            print(nombre, "ERROR", e)
