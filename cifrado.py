"""
Cifra / descifra el estado del bot para que no se pueda leer en GitHub.
  python cifrado.py abrir   -> estado.cifrado  => estado_en_vivo.json
  python cifrado.py cerrar  -> estado_en_vivo.json => estado.cifrado
Usa la contraseña del secreto PANEL_PASSWORD.
"""
import base64
import json
import os
import sys

from panel import cifrar, limpiar, ITERACIONES

CARPETA = os.path.dirname(os.path.abspath(__file__))
CLARO = os.path.join(CARPETA, "estado_en_vivo.json")
CIFRADO = os.path.join(CARPETA, "estado.cifrado")


def descifrar(paquete, password):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    d = lambda k: base64.b64decode(paquete[k])
    clave = PBKDF2HMAC(hashes.SHA256(), 32, d("sal"), paquete.get("iter", ITERACIONES)).derive(password.encode("utf-8"))
    return AESGCM(clave).decrypt(d("iv"), d("datos"), None).decode("utf-8")


def main():
    password = os.environ.get("PANEL_PASSWORD", "")
    if not password:
        raise SystemExit("Falta el secreto PANEL_PASSWORD en GitHub (Settings > Secrets and variables > Actions).")
    if sys.argv[1] == "abrir" and limpiar(password) != password:
        print("Aviso: la contraseña guardada tenía espacios o saltos de línea al principio/final; se ignoran.")
    if sys.argv[1] == "abrir":
        if os.path.exists(CIFRADO):
            with open(CIFRADO, encoding="utf-8") as f:
                paquete = json.load(f)
                texto = None
                for p in (limpiar(password), password):   # la 2ª por estados guardados antes de limpiar
                    try:
                        texto = descifrar(paquete, p)
                        break
                    except Exception:
                        pass
                if texto is None:
                    raise SystemExit("No se pudo abrir el estado: ¿has cambiado la contraseña? "
                                     "Borra estado.cifrado para empezar de cero.")
            with open(CLARO, "w", encoding="utf-8") as f:
                f.write(texto)
    else:
        with open(CLARO, encoding="utf-8") as f:
            paquete = cifrar(f.read(), password)
        with open(CIFRADO, "w", encoding="utf-8") as f:
            json.dump(paquete, f)


if __name__ == "__main__":
    main()
