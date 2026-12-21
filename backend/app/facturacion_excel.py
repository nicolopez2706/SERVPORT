"""Facturación · el Excel de cada control: una hoja por estado, lista para trabajar. Colores de la marca: naranja #E74E12, turquesa #009CB5, gris #554746."""
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .facturacion_control import CAMPOS, ESTADOS, ORDEN, dia
from .facturacion_leer import cuit_lindo, nombre_jur

NARANJA, TURQUESA, GRIS = "E74E12", "009CB5", "554746"
_FINO = Side(style="thin", color="D9D4D3")
_PLATA = '"$" #,##0.00;[Red]-"$" #,##0.00'


def _seguro(v):
    """Un texto que empieza con =, +, - o @ no puede convertirse en fórmula al abrir el Excel (los nombres vienen de archivos de terceros)."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") and len(v) > 1 else v


def _hoja(wb, nombre, cab, filas, anchos, color=GRIS, plata=()):
    ws = wb.create_sheet(nombre[:31])
    ws.append(cab)
    for c in ws[1]:
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=color), Alignment(vertical="center", wrap_text=True)
    for f in filas:
        ws.append([_seguro(v) for v in f])
    for fila in ws.iter_rows(min_row=2):
        for c in fila:
            c.alignment, c.border = Alignment(vertical="top", wrap_text=True), Border(bottom=_FINO)
            if c.column in plata and isinstance(c.value, (int, float)):
                c.number_format = _PLATA
    for i, a in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(i)].width = a
    ws.freeze_panes = "A2"
    if filas:
        ws.auto_filter.ref = ws.dimensions
    return ws


def _jurs(xs):
    return " / ".join(nombre_jur(x["jur"]) for x in xs or [])


def armar(control, items):
    """bytes del .xlsx. `control` = datos del control; `items` = sus comprobantes (completos)."""
    r, punteo = control["resumen"], control["tipo"] == "punteo"
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    titulo = "Punteo de IVA e IIBB" if punteo else "Control de facturas"
    ws["A1"] = f"{titulo} · {control['periodo']}"
    ws["A1"].font = Font(bold=True, size=15, color=NARANJA)
    ws["A2"] = f"Hecho el {str(control['terminado'] or control['creado'])[:16].replace('T', ' ')} · listado: {control['listado']} · carpeta: {', '.join(control['carpetas']) or '(raíz)'}"
    ws["A2"].font = Font(color=GRIS)
    fila = 4

    def bloque(t, pares):
        nonlocal fila
        ws.cell(fila, 1, t).font = Font(bold=True, color=TURQUESA, size=12)
        fila += 1
        for a, b in pares:
            ws.cell(fila, 1, _seguro(a))
            c = ws.cell(fila, 2, _seguro(b))
            c.alignment = Alignment(horizontal="right" if isinstance(b, (int, float)) else "left", wrap_text=True, vertical="top")
            fila += 1
        fila += 1
    bloque("Resultado", [(ESTADOS[e], r["estados"].get(e, 0)) for e in ORDEN if not (punteo and e in ("falta_cargar", "no_factura"))])
    if r.get("por_campo"):
        bloque("Qué está mal cargado", [(CAMPOS.get(k, k), n) for k, n in sorted(r["por_campo"].items(), key=lambda x: -x[1])])
    if r.get("jurisdicciones"):
        ws.cell(fila, 1, "Percepciones de IIBB por jurisdicción").font = Font(bold=True, color=TURQUESA, size=12)
        fila += 1
        for j, t in enumerate(("Jurisdicción", "En Magnus", "En las facturas", "Diferencia"), 1):
            ws.cell(fila, j, t).font = Font(bold=True)
        for x in r["jurisdicciones"]:
            fila += 1
            for j, v in enumerate((x["nombre"], x["magnus"], x["factura"], x["diferencia"]), 1):
                c = ws.cell(fila, j, v)
                if j > 1:
                    c.number_format = _PLATA
        fila += 2
    if control["avisos"]:
        bloque("Avisos", [("•", a) for a in control["avisos"]])
    for col, a in zip("ABCD", (38, 60, 20, 18)):
        ws.column_dimensions[col].width = a

    def base(x):
        return [x["proveedor"], cuit_lindo(x["cuit"]), x["comprobante"], dia(x["fecha"]), x["total"]]
    cab = ["Proveedor", "CUIT", "Comprobante", "Fecha", "Total"]
    por = {e: [x for x in items if x["estado"] == e] for e in ORDEN}
    marca = lambda x: ("Sí" + (f" ({x['nota_persona']})" if x.get("nota_persona") else "")) if x.get("revisado_por") else ""  # noqa: E731
    if not punteo:
        filas = []
        for x in por["falta_cargar"]:
            f = x["factura"] or {}
            filas.append(base(x) + [x.get("codigo_sugerido"), dia(f.get("vto")), f.get("neto"), f.get("iva_total"), sum(i["importe"] for i in f.get("iibb") or []) or None, _jurs(f.get("iibb")), f.get("perc_iva") or None, x["archivo"], x["nota"], marca(x)])
        _hoja(wb, "Faltan cargar", cab + ["Código que corresponde", "Vencimiento", "Neto", "IVA", "Perc. IIBB", "Jurisdicción", "Perc. IVA", "Archivo", "Nota", "Resuelto"], filas,
              [34, 16, 30, 12, 16, 14, 12, 16, 16, 14, 20, 14, 46, 36, 14], NARANJA, (5, 8, 9, 10, 12))
    filas = [base(x) + [c["que"], c["magnus"], c["factura"], c["detalle"], x["archivo"], ", ".join(map(str, x["filas_magnus"])), marca(x)] for x in por["mal_cargada"] for c in x["campos"] if c["estado"] in ("mal", "revisar")]
    _hoja(wb, "Mal cargadas", cab + ["Qué", "En Magnus dice", "En la factura dice", "Detalle", "Archivo", "Fila del listado", "Resuelto"], filas, [34, 16, 30, 12, 16, 24, 28, 28, 50, 46, 10, 14], NARANJA, (5,))
    filas = [base(x) + [c["que"], c["magnus"], c["factura"], c["detalle"], x["archivo"], ", ".join(map(str, x["filas_magnus"])), marca(x)] for x in por["revisar"] for c in x["campos"] if c["estado"] == "revisar"]
    _hoja(wb, "Para revisar", cab + ["Qué", "En Magnus dice", "En la factura dice", "Por qué", "Archivo", "Fila del listado", "Resuelto"], filas, [34, 16, 30, 12, 16, 24, 28, 28, 50, 46, 10, 14], TURQUESA, (5,))
    _hoja(wb, "Sin archivo", cab + ["Fila del listado", "Nota", "Resuelto"], [base(x) + [", ".join(map(str, x["filas_magnus"])), x["nota"] + (" Está cargada más de una vez." if x["mal"] else ""), marca(x)] for x in por["sin_archivo"]],
          [34, 16, 30, 12, 16, 10, 60, 14], TURQUESA, (5,))
    if por["ilegible"] or por["no_factura"]:
        _hoja(wb, "No leídos", ["Archivo", "Qué pasó"], [[x["archivo"], x["nota"]] for e in ("ilegible", "no_factura") for x in por[e]], [70, 80])
    filas = []
    for x in items:
        if x["magnus"] and x["factura"]:
            m, f = x["magnus"], x["factura"]
            iva = m["iva_total"] if m.get("iva_total") is not None else sum(m["iva"].values())
            filas.append(base(x)[:4] + [ESTADOS[x["estado"]], m["codigo"], m["neto"], f["neto"], iva, f["iva_total"], sum(i["importe"] for i in m["iibb"]) or None, _jurs(m["iibb"]),
                                        sum(i["importe"] for i in f["iibb"]) or None, _jurs(f["iibb"]), m["total"], f["total"]])
    _hoja(wb, "Todas comparadas", cab[:4] + ["Resultado", "Código", "Neto Magnus", "Neto factura", "IVA Magnus", "IVA factura", "IIBB Magnus", "Jurisd. Magnus", "IIBB factura", "Jurisd. factura", "Total Magnus", "Total factura"],
          filas, [34, 16, 30, 12, 18, 9, 16, 16, 15, 15, 14, 18, 14, 18, 16, 16], GRIS, (7, 8, 9, 10, 11, 13, 15, 16))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
