"""Exporta a Excel las filas de las listas de materiales (LDM) que están en NARANJA (las ve Ingeniería) y en AMARILLO (las ve otra área:
Abastecimiento, que las tiene que codificar en Magnus). SOLO LECTURA: no abre ninguna planilla de Z: ni modifica nada; arma el archivo con el
último recorrido que guardó zstats.py (de cuándo es, lo dice la hoja «Info»). Si hace falta datos más nuevos, se pide un recorrido nuevo.

Qué trae cada hoja:
  * «Naranjas - Ingeniería»      una fila por cada fila naranja de cada lista: familia, producto, fila de la planilla, código, detalle, cantidad,
                                 y las RUTAS COMPLETAS de la carpeta del producto y del archivo (para pegarlas en el Explorador o en Win+R)
  * «Amarillos - Abastecimiento» lo mismo con las filas amarillas
  * «Productos»                  un renglón por producto con la cantidad de filas naranja y amarillas y de qué archivo salen
  * «Omitidos»                   todo lo que NO se leyó o se salteó (sin lista, acceso roto, ilegible, solo Google, carpetas obsoletas), con motivo y ruta completa
  * «Info»                       de cuándo son los datos, qué productos no se pudieron leer y cómo se contó
Una fila con celdas de los dos colores se cuenta una sola vez, como naranja (la regla es «el peor color de la fila»), igual que en el escáner."""
import base64
import io
import os
import time

from . import zstats
from .permissions import PermissionDenied, require

COLORES = {"naranja": "Naranjas - Ingeniería", "amarillo": "Amarillos - Abastecimiento"}
AREA = {"naranja": "Ingeniería", "amarillo": "Abastecimiento"}
PLURAL = {"naranja": "naranjas", "amarillo": "amarillas"}
PIDEN = {"todos": ("naranja", "amarillo"), "naranja": ("naranja",), "amarillo": ("amarillo",)}


def habilitada():
    """La exportación está APAGADA por defecto: se prende en una PC con EXPORTAR_LISTAS=1 en backend\\.env (por ahora, solo la PC de Nico)."""
    return os.getenv("EXPORTAR_LISTAS", "").strip().lower() in ("1", "true", "si", "sí", "on")


def _ruta_visible(ruta):
    """En el Excel, una lista de Google Sheets se muestra con su dirección web (se abre con un clic) en vez de «google:<id>»."""
    ruta = str(ruta or "")
    return "https://docs.google.com/spreadsheets/d/" + ruta[7:] if ruta.lower().startswith("google:") else ruta


def _lineas(filas, color):
    """Filas (de los productos) con sus filas coloreadas del color pedido, ordenadas por familia, producto y fila."""
    out = []
    for r in sorted(filas, key=lambda r: (r["fam"].lower(), r["prod"].lower())):
        for x in sorted((x for x in r.get("lin", []) if x[1] == color[0]), key=lambda x: x[0]):
            out.append((r, x))
    return out


def _estilo(ws, anchos, filas_datos):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for i, a in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(i)].width = a
    ws.freeze_panes = "A2"
    if filas_datos:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(anchos))}{filas_datos + 1}"


def exportar(u, color="todos", familia=""):
    """Devuelve {"name", "base64", "resumen"} con el Excel. color: «todos», «naranja» o «amarillo»."""
    require(u, "zstats_exportar")
    if not habilitada():
        raise PermissionDenied("La exportación de filas naranja y amarillas no está habilitada en esta PC (se prende con EXPORTAR_LISTAS=1 en backend\\.env).")
    color = (color or "todos").strip().lower()
    if color not in PIDEN:
        raise ValueError(f"Color desconocido «{color}». Elegí «todos», «naranja» o «amarillo».")
    filas, meta = zstats.filas_con_lineas(u, familia)
    if filas is None:
        raise ValueError(meta.get("mensaje") or "Todavía no hay un recorrido de las carpetas para exportar.")
    if not filas:
        raise ValueError(f"No hay carpetas de la familia «{familia}».")

    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    cuentas, recortadas = {}, []
    for col in PIDEN[color]:
        ws = wb.create_sheet(COLORES[col])
        ws.append(["Familia", "Producto", "Fila en la planilla", "Código", "Detalle", "Cantidad", "Archivo", "Carpeta del producto (ruta completa)", "Archivo (ruta completa)"])
        n = 0
        for r, x in _lineas(filas, col):
            # si la planilla no tiene encabezado reconocible, no hay columnas: se muestra el principio de la fila en «Detalle»
            ws.append([r["fam"], r["prod"], x[0], x[2], x[3] or x[5], x[4], r.get("arch", ""), r.get("carp", ""), _ruta_visible(r.get("ruta", ""))])
            n += 1
        cuentas[col] = n
        _estilo(ws, [12, 34, 10, 22, 60, 10, 46, 70, 80], n)
        esperadas = sum(r["n" if col == "naranja" else "a"] for r in filas)
        if n < esperadas:
            recortadas.append(f"{AREA[col]}: se exportaron {n} de {esperadas} filas (hay un tope por lista)")

    # un renglón por producto que tenga alguna fila de los colores pedidos
    ws = wb.create_sheet("Productos")
    ws.append(["Familia", "Producto", "Filas naranja", "Filas amarillas", "Filas de la lista", "Archivo", "Hoja", "Carpeta del producto (ruta completa)", "Archivo (ruta completa)"])
    prods = [r for r in sorted(filas, key=lambda r: (r["fam"].lower(), r["prod"].lower()))
             if r["est"] == "leida" and any(r["n" if c == "naranja" else "a"] for c in PIDEN[color])]
    for r in prods:
        ws.append([r["fam"], r["prod"], r["n"], r["a"], r["filas"], r.get("arch", ""), r.get("hoja", ""), r.get("carp", ""), _ruta_visible(r.get("ruta", ""))])
    _estilo(ws, [12, 34, 13, 15, 16, 46, 22, 70, 80], len(prods))

    sin_ruta = any(r["est"] == "leida" and not r.get("ruta") for r in prods)
    if sin_ruta:
        recortadas.append("Hay productos sin ruta completa: el último recorrido es anterior a esa columna o la lista está solo en Google Sheets. "
                          "Con «Actualizar recorrido» se completan las locales.")
    sin = [r for r in filas if r["est"] != "leida"]
    om = zstats.lista_omitidos(filas)
    ws = wb.create_sheet("Omitidos")
    ws.append(["Qué se omitió", "Familia", "Producto", "Motivo", "Ruta completa (para revisar a mano)"])
    for x in sorted(om, key=lambda x: (x["categoria"], x["familia"].lower(), x["producto"].lower(), x["ruta"])):
        ws.append([x["categoria"], x["familia"], x["producto"], x["motivo"], x["ruta"]])
    _estilo(ws, [28, 14, 34, 70, 90], len(om))
    por_estado = {}
    for r in sin:
        por_estado[r["est"]] = por_estado.get(r["est"], 0) + 1
    ws = wb.create_sheet("Info")
    info = [
        ("Exportado", time.strftime("%d/%m/%Y %H:%M")),
        ("Quién lo pidió", u.get("name") or u.get("email", "")),
        ("Datos del recorrido de", str(meta.get("actualizado", "")).replace("T", " ")),
        ("Carpeta revisada", meta.get("carpeta_revisada", "")),
        ("Filtro de familia", familia or "ninguno"),
        ("Contenido", {"todos": "filas naranja y amarillas", "naranja": "solo filas naranja", "amarillo": "solo filas amarillas"}[color]),
        ("Carpetas revisadas", len(filas)),
        ("Con lista leída", len(filas) - len(sin)),
        ("Productos con filas exportadas", len(prods)),
    ]
    for col in PIDEN[color]:
        info.append((f"Filas {PLURAL[col]} exportadas ({AREA[col]})", cuentas[col]))
    info += [
        ("Sin lista leída (no figuran en este archivo)", len(sin)),
        ("Omitidos (hoja «Omitidos»)", f"{len(om)}: carpetas sin lista leída y carpetas obsoletas salteadas, cada una con su ruta"),
        ("   detalle", ", ".join(f"{k}: {v}" for k, v in sorted(por_estado.items())) or "—"),
        ("Recorrido incompleto", "SÍ: se cortó por tiempo; faltan carpetas" if meta.get("incompleto") else "no"),
        ("Avisos", "; ".join(recortadas) or "—"),
        ("Cómo abrir rápido", "Copiá la celda «Carpeta del producto (ruta completa)» y pegala en la barra de direcciones del Explorador de Windows (o en Win+R) para abrir la carpeta; "
                              "con «Archivo (ruta completa)» se abre la lista directamente. Hace falta tener Z: conectado."),
        ("Cómo se cuenta", "Cada fila de la lista cuenta con el peor color de sus celdas (naranja gana a amarillo). Blanco = sin relleno o relleno blanco."),
        ("Qué significa", "Naranja: ítem sin definir, lo resuelve Ingeniería. Amarillo: insumo definido que Abastecimiento tiene que codificar en Magnus."),
        ("Cuidado", "Es una foto del último recorrido: si alguien corrigió una lista después, este archivo no lo refleja hasta el próximo recorrido."),
    ]
    for k, v in info:
        ws.append([k, v])
    from openpyxl.styles import Alignment, Font
    for c in ws["A"]:
        c.font = Font(bold=True)
    for row in ws.iter_rows():
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 90

    buf = io.BytesIO()
    wb.save(buf)
    nombre = {"todos": "listas_naranjas_y_amarillos", "naranja": "listas_naranjas_ingenieria", "amarillo": "listas_amarillos_abastecimiento"}[color]
    if familia:
        nombre += "_" + "".join(ch for ch in familia if ch.isalnum() or ch in "-_")[:20]
    return {"name": f"{nombre}_{time.strftime('%Y-%m-%d')}.xlsx", "base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "resumen": {"filas": cuentas, "productos": len(prods), "sin_lista": len(sin), "actualizado": meta.get("actualizado", ""),
                        "incompleto": bool(meta.get("incompleto")), "avisos": recortadas}}
