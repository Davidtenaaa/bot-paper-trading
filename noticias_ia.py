"""
Una IA (Claude) lee las noticias importantes del mundo y de la economía y explica,
en español sencillo, cuáles pueden mover los precios, a qué sectores o activos afectan
y en qué sentido. Guarda el resultado cifrado en cache/mundo.cifrado.

Solo funciona si existe el secreto ANTHROPIC_API_KEY en GitHub (lo crea David en su
cuenta de Anthropic). Si no existe, no hace nada y la web sigue como antes.

AVISO: es una opinión automática sobre noticias, no una predicción fiable ni un consejo
de inversión. Se guarda un historial para comprobar con el tiempo si acierta.
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import panel

CARPETA = os.path.dirname(os.path.abspath(__file__))
ARCHIVO = os.path.join(CARPETA, "cache", "mundo.cifrado")
MODELO = os.environ.get("NOTICIAS_MODELO", "claude-opus-5-5").strip()
HORAS = float(os.environ.get("NOTICIAS_HORAS", "1") or 1)
MAX_HIST = 400

FUENTES = [
    ("Google Noticias · Economía", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=es&gl=ES&ceid=ES:es"),
    ("Google Noticias · Mundo", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=es&gl=ES&ceid=ES:es"),
    ("Google News · Business", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en"),
    ("Google News · World", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-US&gl=US&ceid=US:en"),
    ("Google News · Mercados", "https://news.google.com/rss/search?q=stock+market+OR+bitcoin+OR+fed+OR+oil+when:1d&hl=en-US&gl=US&ceid=US:en"),
]
# Canales de YouTube (RSS público: solo títulos y descripciones de los vídeos nuevos)
YOUTUBE = [c for c in os.environ.get("NOTICIAS_YOUTUBE", "").split(",") if c.strip()]

SECTORES = ["Tecnología", "Finanzas", "Salud", "Industria", "Consumo", "Alimentación y hogar",
            "Eléctricas", "Inmobiliario", "Materiales", "Comunicación", "Energía", "Cripto",
            "Oro y materias primas", "Bolsa en general"]

ESQUEMA = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string"},
        "animo": {"type": "string", "enum": ["positivo", "negativo", "mixto", "tranquilo"]},
        "eventos": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "titulo": {"type": "string"},
                "explicacion": {"type": "string"},
                "impacto": {"type": "string", "enum": ["sube", "baja", "incierto"]},
                "fuerza": {"type": "integer", "enum": [1, 2, 3]},
                "sectores": {"type": "array", "items": {"type": "string", "enum": SECTORES}},
                "activos": {"type": "array", "items": {"type": "string"}},
                "fuentes": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["titulo", "explicacion", "impacto", "fuerza", "sectores", "activos", "fuentes"],
            "additionalProperties": False,
        }},
    },
    "required": ["resumen", "animo", "eventos"],
    "additionalProperties": False,
}

INSTRUCCIONES = """Eres un analista que explica las noticias a un principiante español que aprende a invertir con dinero ficticio.
Recibes titulares recientes numerados. Tu trabajo:
1. Elige solo los acontecimientos que de verdad pueden mover precios de mercados (guerras, conflictos, crisis, elecciones, bancos centrales y tipos de interés, inflación, petróleo, aranceles, regulación, resultados de grandes empresas, cripto, catástrofes...). Agrupa titulares que hablan de lo mismo. Ignora deportes, sucesos y cotilleos. Entre 3 y 10 acontecimientos, el más importante primero.
2. Para cada uno: un título corto en español, una explicación de 1-2 frases muy sencillas de por qué podría afectar, el sentido más probable para los sectores afectados (sube, baja o incierto si no está claro), la fuerza (1 poca, 2 media, 3 mucha), los sectores de la lista permitida, los símbolos de activos concretos afectados (usa solo símbolos de la lista que te doy) y los números de los titulares en que te basas.
3. Un resumen de 2-3 frases del ánimo general del mercado hoy.
Sé prudente y honesto: si algo es dudoso, di "incierto". No des consejos de compra o venta."""


def descargar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (bot-paper-trading)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def limpiar_html(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def leer_rss(nombre, url, maximo=25):
    salida = []
    try:
        raiz = ET.fromstring(descargar(url))
    except Exception as e:
        print(f"  {nombre}: no se pudo leer ({e.__class__.__name__})")
        return salida
    for it in raiz.iter("item"):
        ti = limpiar_html(it.findtext("title"))
        if not ti:
            continue
        fe = it.findtext("pubDate") or ""
        try:
            fe = parsedate_to_datetime(fe).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")
        except Exception:
            fe = ""
        u = (it.findtext("link") or "").strip()
        fu = limpiar_html(it.findtext("source")) or nombre
        salida.append({"ti": ti[:220], "fu": fu[:60], "fe": fe, "u": u if u.startswith("https://") else None})
        if len(salida) >= maximo:
            break
    return salida


def leer_youtube(canal):
    canal = canal.strip()
    try:
        if not canal.startswith("UC"):        # @nombre o enlace: buscar el id del canal en su página
            url = canal if canal.startswith("https://") else "https://www.youtube.com/" + canal.lstrip("/")
            m = re.search(r'"(?:channelId|externalId)":"(UC[\w-]{22})"', descargar(url).decode("utf-8", "ignore"))
            if not m:
                print(f"  YouTube {canal}: no encontré el canal")
                return []
            canal = m.group(1)
        raiz = ET.fromstring(descargar(f"https://www.youtube.com/feeds/videos.xml?channel_id={canal}"))
    except Exception as e:
        print(f"  YouTube {canal}: no se pudo leer ({e.__class__.__name__})")
        return []
    ns = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/"}
    autor = raiz.findtext("a:title", default="YouTube", namespaces=ns)
    salida = []
    for e in raiz.findall("a:entry", ns)[:6]:
        ti = e.findtext("a:title", default="", namespaces=ns)
        de = e.findtext("m:group/m:description", default="", namespaces=ns)
        link = e.find("a:link", ns)
        salida.append({"ti": ti[:220], "re": limpiar_html(de)[:400], "fu": f"YouTube · {autor}"[:60],
                       "fe": (e.findtext("a:published", default="", namespaces=ns) or "")[:16].replace("T", " "),
                       "u": link.get("href") if link is not None and (link.get("href") or "").startswith("https://") else None})
    return salida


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


def simbolos_conocidos(password):
    b = panel.leer_buscador(password)
    return {a["s"]: a["n"] for a in (b or {}).get("activos", [])}


def preguntar_ia(titulares, simbolos):
    import anthropic
    client = anthropic.Anthropic()          # lee ANTHROPIC_API_KEY del entorno
    lista = "\n".join(f"[{i}] ({t['fu']}, {t['fe']}) {t['ti']}" + (f" — {t['re']}" if t.get("re") else "")
                      for i, t in enumerate(titulares))
    activos = ", ".join(f"{s}={n}" for s, n in list(simbolos.items()))
    mensaje = f"Activos permitidos (símbolo=nombre): {activos}\n\nTitulares de las últimas horas:\n{lista}"
    args = dict(model=MODELO, max_tokens=16000, system=INSTRUCCIONES,
                messages=[{"role": "user", "content": mensaje}],
                output_config={"format": {"type": "json_schema", "schema": ESQUEMA}})
    if MODELO.startswith(("claude-opus-5", "claude-sonnet-5-5")):
        # Si el modelo principal rechaza la petición, la API la repite con otro modelo.
        r = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **args)
    else:
        r = client.messages.create(**args)
    if r.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"la IA no terminó la respuesta ({r.stop_reason})")
    texto = next(b.text for b in r.content if b.type == "text")
    u = r.usage
    print(f"  Tokens: {u.input_tokens} de entrada, {u.output_tokens} de salida ({r.model})")
    return json.loads(texto), r.model


def main():
    password = os.environ["PANEL_PASSWORD"]
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        print("Sin ANTHROPIC_API_KEY: la IA de noticias está apagada.")
        return
    previo = leer(password)
    forzar = "--forzar" in sys.argv
    if not forzar and time.time() - previo.get("t", 0) < HORAS * 3600 - 300:
        print("Noticias IA: aún no toca.")
        return
    titulares, vistos = [], set()
    for nombre, url in FUENTES:
        for t in leer_rss(nombre, url):
            clave = re.sub(r"\W+", "", t["ti"].lower())[:60]
            if clave not in vistos:
                vistos.add(clave)
                titulares.append(t)
    for canal in YOUTUBE:
        titulares += leer_youtube(canal)
    titulares = titulares[:140]
    print(f"Noticias IA: {len(titulares)} titulares, modelo {MODELO}")
    if len(titulares) < 5:
        print("Muy pocos titulares; se deja el análisis anterior.")
        return
    simbolos = simbolos_conocidos(password)
    res, modelo = preguntar_ia(titulares, simbolos)
    eventos = []
    for e in res.get("eventos", []):
        e["activos"] = [s for s in e.get("activos", []) if s in simbolos][:8]
        e["fuentes"] = [titulares[i] for i in e.get("fuentes", []) if isinstance(i, int) and 0 <= i < len(titulares)][:4]
        eventos.append(e)
    ahora = datetime.now(timezone.utc)
    hist = previo.get("hist", [])
    hist += [{"f": ahora.strftime("%Y-%m-%d %H:%M"), "ti": e["titulo"], "im": e["impacto"], "fz": e["fuerza"],
              "se": e["sectores"], "ac": e["activos"]} for e in eventos]
    datos = {"t": time.time(), "fecha": ahora.strftime("%Y-%m-%d %H:%M"), "modelo": modelo,
             "resumen": res.get("resumen", ""), "animo": res.get("animo", "mixto"),
             "eventos": eventos, "hist": hist[-MAX_HIST:]}
    guardar(datos, password)
    print(f"Noticias IA: {len(eventos)} acontecimientos guardados.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                    # nunca debe parar la revisión del bot
        print(f"Noticias IA: error ({e.__class__.__name__}: {e})")
