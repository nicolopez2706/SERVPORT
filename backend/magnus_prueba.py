"""Prueba previa de la lectura de pedidos de Magnus. NO escribe nada: ni en Magnus, ni en el portal, ni en ningún archivo.
Sirve para comprobar, antes de prender la lectura en el portal, que la fuente del .env se lee bien y qué pedidos entrarían.

    cd C:\\proyecto-servelec\\backend
    python magnus_prueba.py              (usa la fuente que está en el .env)
    python magnus_prueba.py archivo      (fuerza el Excel/CSV: MAGNUS_PEDIDOS)
    python magnus_prueba.py sql          (fuerza la conexión SQL de solo lectura: MAGNUS_SQL_CONN)
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import magnus_pedidos as M  # noqa: E402
from app.config import settings  # noqa: E402


def p(*a):
    print(*a, flush=True)


origen = sys.argv[1] if len(sys.argv) > 1 else None
if origen not in (None, "sql", "archivo"):
    p("Uso: python magnus_prueba.py [sql|archivo]")
    sys.exit(2)

p("Fuente configurada:", M.fuente_configurada() or "NINGUNA (poné MAGNUS_PEDIDOS o MAGNUS_SQL_CONN en el .env)")
if M.fuente_configurada() == "archivo" or origen == "archivo":
    p("Archivo o carpeta:", settings.magnus_pedidos or "(vacío)")
if settings.magnus_listado:
    p("Listado de artículos (Ped/Dev y Línea):", settings.magnus_listado)
p(f"Entran: estado {sorted(settings.magnus_estados)} | comprobantes {sorted(settings.magnus_comprobantes)} | "
  f"desde {settings.magnus_desde or 'siempre'}")

try:
    pedidos, info = M.leer_pedidos(origen)
except M.PedidosError as e:
    p("\nNO SE PUDO LEER:", e)
    sys.exit(1)

p(f"\nLeídos: {info['pedidos']} pedidos, {info['renglones']} renglones. Fuente: {info.get('fuente')}")
for a in info.get("avisos", []):
    p("  aviso:", a)

estados = Counter(x["estado"] for x in pedidos)
p("\nPor estado:", dict(estados))

entran, fuera = [], Counter()
for x in pedidos:
    if not M.estado_ok(x):
        fuera["estado"] += 1
    elif not M.comprobante_ok(x):
        fuera[f"comprobante {x['comprobante']}"] += 1
    elif not M.fecha_ok(x):
        fuera["fecha anterior a MAGNUS_DESDE"] += 1
    else:
        entran.append(x)
p(f"\nEntrarían {len(entran)} pedidos. Quedan afuera: {dict(fuera) or 'ninguno'}")

equipos = Counter()
ignorados = 0
sin_pedev = 0
for x in entran:
    if not x.get("ped_dev"):
        sin_pedev += 1
    n = 0
    for r in x["renglones"]:
        if M.renglon_ignorado(r["codigo"], r.get("linea")):
            ignorados += 1
            continue
        n += 1
        tipo, _motivo, firme = M.sugerir_tipo(r["codigo"], x["comprobante"], r.get("linea"))
        equipos[(tipo or "sin sugerencia") + (" (firme)" if firme else " (a confirmar)")] += 1
    p(f"  interno {x['interno']:<6} comp {x['comprobante']!s:<4} {str(x['cliente'])[:34]:<34} {n:>2} equipos  entrega {x.get('entrega') or '-'}")
p(f"\nEquipos: {sum(equipos.values())} {dict(equipos)}; renglones ignorados (servicio, envío…): {ignorados}")
p(f"Pedidos sin número Ped/Dev: {sin_pedev} de {len(entran)} (se llaman «Pedido int. N · cliente» hasta que se conozca)")
p("\nNo se escribió nada. Si esto coincide con lo esperado, usá «Ver qué entraría» en el portal y después «Leer pedidos ahora».")
