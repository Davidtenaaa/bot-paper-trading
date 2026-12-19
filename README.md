# 🤖 Bot de paper trading (dinero ficticio)

Bot de aprendizaje que simula operaciones con **dinero ficticio**. No usa dinero real ni se conecta a ningún broker. Nada de esto es una recomendación de inversión.

- **Estrategia:** cruce de medias móviles (EMA 9/21) en velas diarias, stop loss 5%, take profit 15%.
- **Dónde funciona:** GitHub Actions lo ejecuta solo cada 15 minutos (`.github/workflows/bot.yml`).
- **Web:** la página visual está en `docs/index.html` (GitHub Pages) y pide contraseña.
- **Privacidad:** el estado del bot y los datos de la web van cifrados con la contraseña del secreto `PANEL_PASSWORD`.

**Empezar de cero:** pestaña *Actions* → *Bot paper trading* → *Run workflow* → escribe la cantidad en *capital*.
