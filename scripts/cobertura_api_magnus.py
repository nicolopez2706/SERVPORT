"""Mide cuántos artículos de las exportaciones de Magnus ve la API (solo LEE: hace GET a /getproductsv2, nunca escribe).

Sirve para decidir si el cruce de amarillos puede leer directo de la API o si todavía hace falta subir las exportaciones.
La API solo devuelve los productos marcados «mostrar en web»; este script dice cuántos de tus artículos quedan afuera.

Las credenciales NO van en el comando ni en el chat: se leen de las variables del archivo backend\\.env de esta PC
    MAGNUS_API_URL    -> URL de datos, p. ej. https://tienda.servelec.com.ar/developer/api/v2
    MAGNUS_API_TOKEN  -> token de acceso vigente (dura 1 hora; se pide con el recurso de emisión de la guía de Maxi)
El script nunca muestra ni guarda el token.

Uso (PowerShell COMÚN):
    cd C:\\servport\\backend
    .\\.venv\\Scripts\\python.exe ..\\scripts\\cobertura_api_magnus.py                 # prueba con 5 páginas
    .\\.venv\\Scripts\\python.exe ..\\scripts\\cobertura_api_magnus.py --paginas 200     # recorre todo el catálogo (20 productos por página)
    .\\.venv\\Scripts\\python.exe ..\\scripts\\cobertura_api_magnus.py --campo-codigo NOMBRE   # si el campo del código no se detecta solo

Compara contra «la última exportación guardada» (la que dejó el Cruce de amarillos en backend\\data\\magnus_indice.json).
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(RAIZ))
CANDIDATOS = ["product_id", "Product_Id", "ProductId", "code", "Code", "sku", "SKU", "codigo", "Codigo", "id", "Id"]


def cargar_env():
    """Lee backend\\.env sin mostrarlo (solo las variables MAGNUS_API_* que no estén ya en el entorno)."""
    f = RAIZ / ".env"
    if not f.exists():
        return
    for linea in f.read_text(encoding="utf-8", errors="replace").splitlines():
        linea = linea.strip()
        if linea.startswith("MAGNUS_API_") and "=" in linea and not linea.startswith("#"):
            k, v = linea.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def pedir(url, token, pagina):
    q = urllib.parse.urlencode({"Pagenumber": pagina, "Pagesize": 20})
    req = urllib.request.Request(f"{url.rstrip('/')}/getproductsv2?{q}", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("latin-1"))        # la API responde en latin-1
    except urllib.error.HTTPError as e:
        sys.exit(f"La API contestó {e.code}. " + ("El token venció o no sirve: pedí uno nuevo." if e.code == 401 else "Probá más tarde."))
    except OSError as e:
        sys.exit(f"No pude conectar con la API: {e.__class__.__name__}")


def productos(resp):
    """La estructura de la respuesta no está documentada acá: se acepta una lista, o un diccionario con una lista adentro."""
    if isinstance(resp, list):
        return resp
    if isinstance(resp, dict):
        for v in resp.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paginas", type=int, default=5, help="cuántas páginas leer (20 productos cada una). Default 5.")
    ap.add_argument("--campo-codigo", help="nombre del campo que trae el código del artículo (si no se detecta solo)")
    a = ap.parse_args()
    cargar_env()
    url, token = os.getenv("MAGNUS_API_URL", ""), os.getenv("MAGNUS_API_TOKEN", "")
    if not url or not token:
        sys.exit("Faltan MAGNUS_API_URL y MAGNUS_API_TOKEN en backend\\.env (o en el entorno). No los pegues en el chat.")
    from app import cruce_amarillos as ca, magnus_articulos as ma
    fichas, _info = ca.cargar_indice()
    if not fichas:
        sys.exit("No hay una exportación guardada para comparar: corré antes el Cruce de amarillos con las exportaciones.")
    mios = {ma.formato(c) for c in fichas}

    vistos, campo, primero = set(), a.campo_codigo, None
    for pag in range(1, a.paginas + 1):
        lista = productos(pedir(url, token, pag))
        if not lista:
            print(f"Página {pag}: vacía. Fin del catálogo.")
            break
        if primero is None:
            primero = lista[0]
            print("Campos que trae cada producto (revisalos, no se inventó ninguno):")
            print("  " + ", ".join(sorted(primero.keys())))
            if not campo:
                campo = next((c for c in CANDIDATOS if c in primero), None)
            if not campo:
                sys.exit("No pude detectar el campo del código. Volvé a correr con --campo-codigo NOMBRE (uno de los de arriba).")
            print(f"Campo de código usado: {campo}  (ejemplo: {primero.get(campo)!r})\n")
        for p in lista:
            if p.get(campo):
                vistos.add(ma.formato(str(p[campo])))
    if not vistos:
        sys.exit("La API no devolvió ningún código.")
    en_api = len(vistos & mios)
    print(f"Leídos de la API: {len(vistos)} códigos distintos.")
    print(f"Artículos de tus exportaciones: {len(mios)}. Los que la API ve: {en_api} ({100 * en_api / len(mios):.1f}%).")
    print(f"En la API y no en tus exportaciones: {len(vistos - mios)}.")
    if a.paginas < 200:
        print("\nOjo: se leyeron solo algunas páginas; para el número final usá --paginas 200.")
    print("Si el porcentaje es bajo, la API no alcanza para el cruce de amarillos: se sigue con las exportaciones.")


if __name__ == "__main__":
    main()
