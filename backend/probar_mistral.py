"""Prueba, contra TU cuenta de Mistral, que los modelos del multi-agente funcionan ANTES de importar los flujos en n8n.

Qué comprueba (cada prueba cuesta fracciones de centavo):
  1. La clave sirve y la cuenta ve los modelos que usa el flujo (los nombres salen de n8n_agentes/generar.py).
  2. Cada modelo sabe USAR HERRAMIENTAS (lo que hacen los agentes).
  3. El modelo grande lee una FOTO (image_url en base64) y un PDF (document_url en base64) y contesta en JSON (lo que hace el lector de adjuntos).
Además muestra a qué modelo real apunta un alias como «mistral-small-latest».

Uso (PowerShell COMÚN, en la carpeta backend):
    .\\.venv\\Scripts\\python.exe probar_mistral.py
Pide la clave en pantalla (no se ve al escribirla y NO se guarda en ningún archivo). También sirve la variable de entorno MISTRAL_API_KEY.
La clave nunca se imprime. No usa el portal ni n8n."""
import base64
import getpass
import importlib.util
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

API = "https://api.mistral.ai/v1"
RAIZ = Path(__file__).resolve().parents[1]


def _config():
    """Los modelos que de verdad usa el flujo (se leen del generador, para no probar otros)."""
    spec = importlib.util.spec_from_file_location("generar", RAIZ / "n8n_agentes" / "generar.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


def _llamar(clave, metodo, ruta, cuerpo=None, timeout=120):
    """Una llamada a la API. Devuelve (código HTTP, JSON o texto). No imprime ni guarda la clave."""
    datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
    req = urllib.request.Request(API + ruta, data=datos, method=metodo,
                                 headers={"Authorization": "Bearer " + clave, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:                                  # nosec B310: dirección fija https
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(txt)
        except ValueError:
            return e.code, txt[:300]
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return 0, f"sin conexión: {e}"


def _png_con_texto():
    """Una foto de prueba (PNG) con un código escrito, hecha con Pillow (ya está instalado con el portal)."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (520, 140), "white")
    d = ImageDraw.Draw(im)
    try:
        f = ImageFont.load_default(size=40)
    except TypeError:
        f = ImageFont.load_default()
    d.text((20, 45), "RIT4H2MA  15 kVA", fill="black", font=f)
    import io
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _pdf_con_texto(texto="RIT4H2MA 15 kVA 380 V"):
    """Un PDF mínimo válido de una página con texto, escrito a mano (sin librerías)."""
    cont = f"BT /F1 24 Tf 60 700 Td ({texto}) Tj ET".encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(cont) + cont + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, pos = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        pos.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for p in pos:
        out += b"%010d 00000 n \n" % p
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


SISTEMA_LECTOR = ("Sos un extractor de datos técnicos. Copiá solo lo que está escrito. Respondé SOLO un JSON: "
                  '{"atributos": [{"nombre": string, "valor": string}]}.')


def pruebas(clave, g, salida=print):
    """Corre todas las pruebas. Devuelve la lista de (nombre, ok, detalle)."""
    res = []

    def anotar(nombre, ok, detalle=""):
        res.append((nombre, ok, detalle))
        salida(f"  {'OK   ' if ok else 'FALLA'} {nombre}" + (f" — {detalle}" if detalle else ""))

    cod, js = _llamar(clave, "GET", "/models")
    if cod != 200:
        anotar("La clave sirve y la cuenta lista modelos", False, f"HTTP {cod}: {str(js)[:200]}")
        return res
    modelos = js.get("data", []) if isinstance(js, dict) else []
    por_id = {m.get("id"): m for m in modelos}
    alias = {a: m.get("id") for m in modelos for a in (m.get("aliases") or [])}
    anotar("La clave sirve y la cuenta lista modelos", True, f"{len(modelos)} modelos visibles")

    usados = sorted({c["modelo"] for c in g.AGENTES_CFG.values()} | {g.EXTRACTOR["modelo"]})
    for m in usados:
        existe = m in por_id or m in alias
        real = por_id[m]["id"] if m in por_id else alias.get(m)
        anotar(f"La cuenta ve el modelo «{m}»", existe, (f"apunta a «{real}»" if existe and real != m else "") if existe else "no aparece en la lista de tu cuenta: elegí otro en n8n o cambialo en generar.py")
        if existe and m in por_id:
            caps = (por_id[m].get("capabilities") or {})
            anotar(f"«{m}» declara herramientas y visión", bool(caps.get("function_calling")) , f"capacidades: {', '.join(k for k, v in caps.items() if v) or 'no informa'}")

    herramienta = {"type": "function", "function": {"name": "sumar", "description": "Suma dos números enteros.",
                   "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}, "required": ["a", "b"]}}}
    for m in usados:
        t0 = time.time()
        cod, js = _llamar(clave, "POST", "/chat/completions", {"model": m, "temperature": g.TEMPERATURA, "max_tokens": 1500, "tools": [herramienta], "tool_choice": "auto",
                                                              "messages": [{"role": "user", "content": "¿Cuánto es 17 + 25? Usá la herramienta sumar."}]})
        try:
            llamadas = js["choices"][0]["message"].get("tool_calls") or []
            args = json.loads(llamadas[0]["function"]["arguments"]) if llamadas else {}
            ok = cod == 200 and llamadas and llamadas[0]["function"]["name"] == "sumar" and {int(args.get("a")), int(args.get("b"))} == {17, 25}
            anotar(f"«{m}» usa herramientas", bool(ok), f"{time.time() - t0:.1f} s, {js.get('usage', {}).get('total_tokens', '?')} tokens" if ok else f"HTTP {cod}, no llamó bien a la herramienta")
        except (KeyError, IndexError, TypeError, ValueError):
            anotar(f"«{m}» usa herramientas", False, f"HTTP {cod}: {str(js)[:200]}")

    m = g.EXTRACTOR["modelo"]
    casos = [("lee una FOTO (PNG)", {"type": "image_url", "image_url": "data:image/png;base64," + base64.b64encode(_png_con_texto()).decode()}),
             ("lee un PDF", {"type": "document_url", "document_url": "data:application/pdf;base64," + base64.b64encode(_pdf_con_texto()).decode()})]
    for nombre, parte in casos:
        t0 = time.time()
        cod, js = _llamar(clave, "POST", "/chat/completions", {"model": m, "temperature": 0, "max_tokens": 1500, "response_format": {"type": "json_object"},
                                                              "messages": [{"role": "system", "content": SISTEMA_LECTOR},
                                                                           {"role": "user", "content": [{"type": "text", "text": "Extraé los atributos técnicos del archivo adjunto."}, parte]}]})
        try:
            cont = js["choices"][0]["message"]["content"]
            if isinstance(cont, list):
                cont = "\n".join(x.get("text", "") for x in cont if isinstance(x, dict) and x.get("type") == "text")
            datos = json.loads(cont)
            leyo = "RIT4H2MA" in cont.upper().replace(" ", "")
            anotar(f"«{m}» {nombre} y contesta en JSON", cod == 200 and isinstance(datos, dict) and leyo, f"{time.time() - t0:.1f} s" + ("" if leyo else "; no encontró el código RIT4H2MA"))
        except (KeyError, IndexError, TypeError, ValueError):
            anotar(f"«{m}» {nombre} y contesta en JSON", False, f"HTTP {cod}: {str(js)[:200]}")
    return res


def main():
    clave = os.environ.get("MISTRAL_API_KEY", "").strip() or getpass.getpass("Pegá tu clave de la API de Mistral (no se ve al escribir ni se guarda): ").strip()
    if not clave:
        raise SystemExit("Hace falta la clave de la API de Mistral.")
    g = _config()
    print(f"Modelos del flujo: grande «{g.GRANDE}», chico «{g.CHICO}». Probando contra tu cuenta…\n")
    res = pruebas(clave, g)
    fallas = [r for r in res if not r[1]]
    print("\n" + ("Todo en orden: podés importar el flujo en n8n." if not fallas else f"{len(fallas)} prueba(s) con problema: copiá las líneas «FALLA» (la clave no aparece en ellas) y revisamos."))
    sys.exit(1 if fallas else 0)


if __name__ == "__main__":
    main()
