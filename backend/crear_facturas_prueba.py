"""Crea facturas y un export de Magnus INVENTADOS para probar la sección Facturación sin tocar Z: ni datos reales.

    python crear_facturas_prueba.py                      (los deja en C:\\servport\\facturas_prueba, al lado de «backend»)
    python crear_facturas_prueba.py D:\\otra_carpeta

Arma: una carpeta por mes con facturas en PDF (con texto, con código QR, escaneadas), «export_magnus_prueba.xlsx» con errores puestos a propósito y «punteo_iva_prueba.xlsx».
Los proveedores, los CUIT y los importes no existen: cualquier parecido es casualidad."""
import base64
import json
import sys
import zlib
from pathlib import Path

PERIODO = "2026-11"
CARPETA = "2026-11 Noviembre"


def _cuit(base10):
    r = 11 - sum(int(a) * b for a, b in zip(base10, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return base10 + str(0 if r == 11 else 9 if r == 10 else r)


EMPRESA = {"cuit": _cuit("3070000001"), "nombre": "SERVELEC S.R.L."}
PROV = {"cables": (_cuit("3071111111"), "Cables del Centro S.A."), "bobinas": (_cuit("3072222222"), "Bobinados Ejemplo SRL"), "flete": (_cuit("3073333333"), "Transporte La Prueba S.R.L."),
        "tornillos": (_cuit("3074444444"), "Tornillería Ñandú S.A."), "mono": (_cuit("2030555555"), "Pérez Juan Ejemplo"), "luz": (_cuit("3075555555"), "Energía Ficticia S.A."),
        "chapa": (_cuit("3076666666"), "Chapas y Perfiles Demo S.A."), "limpieza": (_cuit("3077777777"), "Limpieza Modelo S.R.L.")}


def _p(v, sep="."):
    s = f"{v:,.2f}"
    return s.replace(",", "·").replace(".", ",").replace("·", ".") if sep == "." else s


def _dia(iso):
    return "/".join(reversed(iso.split("-")))


def factura(prov, cod, pv, nro, fecha, neto=0.0, alic=21, iibb=None, vto=None, perc_iva=0.0, receptor="propio", exento=0.0, total=None):
    """Datos de una factura inventada. `iibb` = (nombre de la jurisdicción, importe)."""
    iva = round(neto * alic / 100, 2) if cod in (1, 2, 3, 51) else 0.0
    t = total if total is not None else round(neto + iva + exento + perc_iva + (iibb[1] if iibb else 0), 2)
    return {"cuit": PROV[prov][0], "razon": PROV[prov][1], "cod": cod, "letra": {1: "A", 2: "A", 3: "A", 6: "B", 8: "B", 11: "C", 13: "C"}[cod], "pv": pv, "nro": nro, "fecha": fecha, "vto": vto, "neto": neto,
            "alic": alic, "iva": iva, "iibb": iibb, "perc_iva": perc_iva, "exento": exento, "total": t, "receptor": receptor}


def qr_texto(f):
    doc = {"propio": (80, int(EMPRESA["cuit"])), "cf": (99, 0)}[f["receptor"]]
    d = {"ver": 1, "fecha": f["fecha"], "cuit": int(f["cuit"]), "ptoVta": f["pv"], "tipoCmp": f["cod"], "nroCmp": f["nro"], "importe": f["total"], "moneda": "PES", "ctz": 1,
         "tipoDocRec": doc[0], "nroDocRec": doc[1], "tipoCodAut": "E", "codAut": 76450000000000 + f["nro"]}
    return "https://www.arca.gob.ar/fe/qr/?p=" + base64.b64encode(json.dumps(d).encode()).decode()


# ------------------------------------------------------------------ un PDF mínimo, hecho a mano (sin librerías extra)
class Pdf:
    def __init__(self):
        self.paginas = []

    def pagina(self, textos=(), imagenes=()):
        """textos: (x, y desde arriba, tamaño, texto); imagenes: (imagen de Pillow, x, y desde arriba, ancho, alto)."""
        self.paginas.append((list(textos), list(imagenes)))

    def bytes(self):
        objs = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
        kids = []

        def nuevo(b):
            objs.append(b)
            return len(objs)
        for textos, imgs in self.paginas:
            c, xo = [], []
            for n, (im, x, y, w, h) in enumerate(imgs):
                im = im.convert("L")
                z = zlib.compress(im.tobytes(), 6)
                i = nuevo(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n" % (im.width, im.height, len(z)) + z + b"\nendstream")
                xo.append(b"/Im%d %d 0 R" % (n, i))
                c.append(b"q %.2f 0 0 %.2f %.2f %.2f cm /Im%d Do Q" % (w, h, x, 842 - y - h, n))
            for x, y, t, s in textos:
                e = s.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
                c.append(b"BT /F1 %g Tf %.2f %.2f Td (%s) Tj ET" % (t, x, 842 - y, e))
            cont = b"\n".join(c)
            ci = nuevo(b"<< /Length %d >>\nstream\n" % len(cont) + cont + b"\nendstream")
            kids.append(nuevo(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> /XObject << " + b" ".join(xo) + b" >> >> /Contents %d 0 R >>" % ci))
        objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objs[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
        out, pos = b"%PDF-1.4\n", []
        for n, o in enumerate(objs, 1):
            pos.append(len(out))
            out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
        x = len(out)
        return out + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % p for p in pos) + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, x)


def img_qr(texto):
    """Imagen del QR (None si no está instalada la librería: la factura sale igual, sin QR)."""
    try:
        import zxingcpp
        from PIL import Image
        im = zxingcpp.create_barcode(texto, zxingcpp.BarcodeFormat.QRCode).to_image(scale=4)
        return Image.frombuffer("L", (im.shape[1], im.shape[0]), bytes(memoryview(im)), "raw", "L", 0, 1).copy()
    except ImportError:
        return None


TITULO = {1: "FACTURA", 2: "NOTA DE DÉBITO", 3: "NOTA DE CRÉDITO", 6: "FACTURA", 8: "NOTA DE CRÉDITO", 11: "FACTURA", 13: "NOTA DE CRÉDITO"}


def hoja_arca(f, copia="ORIGINAL"):
    """Renglones con la disposición de las facturas de «Comprobantes en línea»."""
    rec = (EMPRESA["cuit"], EMPRESA["nombre"], "IVA Responsable Inscripto") if f["receptor"] == "propio" else ("", "", "Consumidor Final")
    t = [(270, 30, 11, copia), (285, 60, 22, f["letra"]), (278, 74, 7, f"COD. {f['cod']:03d}"), (330, 62, 16, TITULO[f["cod"]]),
         (330, 86, 9, f"Punto de Venta:   {f['pv']:05d}    Comp. Nro:   {f['nro']:08d}"), (330, 100, 9, f"Fecha de Emisión:  {_dia(f['fecha'])}"),
         (30, 90, 9, f"Razón Social:  {f['razon']}"), (30, 106, 9, "Domicilio Comercial: Calle Falsa 123 - Córdoba"), (30, 122, 9, "Condición frente al IVA:  IVA Responsable Inscripto"),
         (330, 116, 9, f"CUIT:  {f['cuit']}"), (330, 128, 9, f"Ingresos Brutos:  904-{f['cuit'][2:10]}"), (330, 140, 9, "Fecha de Inicio de Actividades:  01/03/2004")]
    if f["vto"]:
        t += [(30, 162, 9, "Período Facturado Desde:  01/11/2026   Hasta:  30/11/2026"), (330, 162, 9, f"Fecha de Vto. para el pago:  {_dia(f['vto'])}")]
    t += [(30, 184, 9, f"CUIT:  {rec[0]}"), (200, 184, 9, f"Apellido y Nombre / Razón Social:  {rec[1]}"), (30, 198, 9, f"Condición frente al IVA:  {rec[2]}"),
          (30, 230, 8, "Código"), (90, 230, 8, "Producto / Servicio"), (300, 230, 8, "Cantidad"), (380, 230, 8, "Precio Unit."), (500, 230, 8, "Subtotal"),
          (30, 246, 8, "001"), (90, 246, 8, "Materiales varios 21% s/pedido 4450"), (310, 246, 8, "1,00"), (380, 246, 8, _p(f["neto"] or f["total"])), (500, 246, 8, _p(f["neto"] or f["total"]))]
    y = 600
    if f["letra"] == "A":
        izq = [("Per./Ret. de Impuesto a las Ganancias", "", 0.0), ("Per./Ret. de IVA", "", f["perc_iva"]), ("Per./Ret. Ingresos Brutos", f["iibb"][0] if f["iibb"] else "", f["iibb"][1] if f["iibb"] else 0.0),
               ("Impuestos Internos", "", 0.0), ("Impuestos Municipales", "", 0.0)]
        der = [("Importe Neto Gravado: $", f["neto"])] + [(f"IVA {str(a).replace('.', ',')}%: $", f["iva"] if a == f["alic"] else 0.0) for a in (27, 21, 10.5, 5, 2.5, 0)] + \
              [("Importe Otros Tributos: $", round(f["perc_iva"] + (f["iibb"][1] if f["iibb"] else 0), 2)), ("Importe Total: $", f["total"])]
        t += [(30, y - 14, 8, "Otros Tributos"), (30, y - 2, 8, "Descripción"), (190, y - 2, 8, "Detalle"), (290, y - 2, 8, "Importe")]
        for n, (a, b, v) in enumerate(izq):
            t += [(30, y + 12 + 13 * n, 8, a), (190, y + 12 + 13 * n, 8, b), (290, y + 12 + 13 * n, 8, _p(v))]
        for n, (a, v) in enumerate(der):
            t += [(370, y - 1 + 13 * n, 9, a), (505, y - 1 + 13 * n, 9, _p(v))]
    else:
        t += [(370, y, 9, "Subtotal: $"), (505, y, 9, _p(f["total"])), (370, y + 14, 9, "Importe Total: $"), (505, y + 14, 9, _p(f["total"]))]
        if f["letra"] == "B":
            t += [(30, y, 8, "Régimen de Transparencia Fiscal al Consumidor (Ley 27.743)"), (30, y + 14, 8, f"IVA Contenido: $ {_p(f['total'] - f['total'] / 1.21)}")]
    return t + [(200, 770, 9, f"CAE N°:  {76450000000000 + f['nro']}"), (380, 770, 9, "Fecha de Vto. de CAE:  30/11/2026"), (200, 790, 8, "Comprobante Autorizado")]


def hoja_sistema(f):
    """Otra disposición: la de un sistema de gestión, con los totales en una tabla (títulos arriba, importes abajo)."""
    t = [(30, 50, 15, f["razon"]), (30, 66, 8, "Av. Siempreviva 742 - Buenos Aires - IVA RESPONSABLE INSCRIPTO"), (290, 50, 20, f["letra"]), (283, 62, 7, f"Cod. {f['cod']:02d}"),
         (350, 48, 13, TITULO[f["cod"]]), (350, 64, 10, f"N° {f['pv']:04d}-{f['nro']:08d}"), (350, 78, 10, f"FECHA: {_dia(f['fecha'])}"),
         (350, 92, 8, f"C.U.I.T.: {f['cuit'][:2]}-{f['cuit'][2:10]}-{f['cuit'][10]}"), (350, 103, 8, f"ING. BRUTOS: 902-{f['cuit'][2:10]}"), (350, 114, 8, "INICIO DE ACTIVIDADES: 01/02/1998"),
         (30, 140, 9, f"Señor(es): {EMPRESA['nombre'] if f['receptor'] == 'propio' else 'CONSUMIDOR FINAL'}"), (350, 140, 9, f"CUIT: {EMPRESA['cuit'][:2]}-{EMPRESA['cuit'][2:10]}-{EMPRESA['cuit'][10]}" if f["receptor"] == "propio" else ""),
         (30, 156, 9, "Remito: 0003-00009911"), (350, 156, 9, f"VENCIMIENTO: {_dia(f['vto'])}" if f["vto"] else ""),
         (30, 190, 9, "CANT."), (90, 190, 9, "DETALLE"), (420, 190, 9, "P. UNITARIO"), (510, 190, 9, "IMPORTE"), (30, 206, 9, "10,00"), (90, 206, 9, "Artículos según pedido"), (430, 206, 9, _p(f["neto"] / 10)), (510, 206, 9, _p(f["neto"]))]
    cols = [("SUBTOTAL", f["neto"]), (f"IVA {str(f['alic']).replace('.', ',')}%", f["iva"])]
    if f["iibb"]:
        cols.append((f"PERC. IIBB {f['iibb'][0]}", f["iibb"][1]))
    if f["perc_iva"]:
        cols.append(("PERC. IVA", f["perc_iva"]))
    cols.append(("TOTAL", f["total"]))
    for n, (a, v) in enumerate(cols):
        t += [(35 + n * 112, 690, 8, a), (35 + n * 112, 706, 10, _p(v))]
    return t + [(230, 780, 9, f"C.A.E.: {76450000000000 + f['nro']}"), (400, 780, 9, "Vto. CAE: 30/11/2026")]


def pdf(f, hoja=hoja_arca, qr=True, copias=1):
    p = Pdf()
    im = img_qr(qr_texto(f)) if qr else None
    for c in range(copias):
        t = hoja(f, ("ORIGINAL", "DUPLICADO", "TRIPLICADO")[c]) if hoja is hoja_arca else hoja(f)
        p.pagina(t, [(im, 40, 725, 85, 85)] if im else [])
    return p.bytes()


def escanear(datos, dpi=200, giro=0.6, vuelta=0):
    """Convierte un PDF en un «escaneo»: una imagen apenas torcida y con ruido, sin texto."""
    import random

    import pypdfium2
    from PIL import Image, ImageFilter
    p = Pdf()
    doc = pypdfium2.PdfDocument(datos)
    for i in range(len(doc)):
        im = doc[i].render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
        im = im.rotate(giro, expand=False, fillcolor=255, resample=Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
        al = random.Random(7)  # nosec B311
        ruido = Image.new("L", (im.width // 4, im.height // 4))
        ruido.putdata([al.randint(222, 255) for _ in range(ruido.width * ruido.height)])
        im = Image.composite(im, Image.new("L", im.size, 225), ruido.resize(im.size).point(lambda v: 255 if v > 224 else 170))
        if vuelta:
            im = im.rotate(vuelta, expand=True)
        p.pagina((), [(im, 0, 0, 595, 842)])
    doc.close()
    return p.bytes()


def casos():
    """[(nombre del archivo, factura, cómo se arma el PDF, renglón de Magnus o None, qué tiene que decir el control)]"""
    A, S = hoja_arca, hoja_sistema
    c = []

    def mag(f, codigo=None, **cambios):
        j = {"Córdoba": "904 - Córdoba", "Buenos Aires": "902 - Buenos Aires", "CABA": "901 - CABA"}.get((f["iibb"] or ("",))[0], "")
        d = {"cod": codigo or (32 if f["receptor"] == "propio" else 36), "tipo": {"F": "FACTURA", "NC": "NOTA DE CREDITO"}["NC" if f["cod"] in (3, 8, 13) else "F"] + " " + f["letra"], "nro": f"{f['letra']} {f['pv']:04d}-{f['nro']:08d}",
             "fecha": f["fecha"], "vto": f["vto"], "cuit": f["cuit"], "razon": f["razon"].upper(), "neto": f["neto"], "iva21": f["iva"] if f["alic"] == 21 else 0, "iva105": f["iva"] if f["alic"] == 10.5 else 0,
             "exento": 0 if f["letra"] == "A" else f["total"], "perc_iva": f["perc_iva"], "iibb": f["iibb"][1] if f["iibb"] else 0, "jur": j, "total": f["total"]}
        d.update(cambios)
        return d
    f = factura("cables", 1, 3, 15201, "2026-11-03", 100000, iibb=("Córdoba", 3000), vto="2026-12-03")
    c.append(("FC 15201.pdf", f, lambda f=f: pdf(f, A, copias=3), mag(f), "ok"))
    f = factura("bobinas", 1, 5, 880, "2026-11-04", 250000, iibb=("Buenos Aires", 6250), vto="2026-11-19", perc_iva=7500)
    c.append(("bobinados nov.pdf", f, lambda f=f: pdf(f, S), mag(f), "ok"))
    f = factura("cables", 1, 3, 15240, "2026-11-10", 80000, iibb=("Córdoba", 2400), vto="2026-12-10")
    c.append(("scan0001.pdf", f, lambda f=f: escanear(pdf(f, A)), mag(f), "ok"))
    f = factura("tornillos", 1, 12, 3344, "2026-11-05", 40000, vto="2026-12-05")
    c.append(("tornilleria 3344.pdf", f, lambda f=f: pdf(f, A), mag(f, iva21=0, iva105=4200, total=44200), "mal_cargada"))
    f = factura("bobinas", 1, 5, 901, "2026-11-12", 60000, iibb=("Córdoba", 1800), vto="2026-11-27")
    c.append(("bobinados 2.pdf", f, lambda f=f: pdf(f, S), mag(f, jur="902 - Buenos Aires"), "mal_cargada"))
    f = factura("flete", 1, 2, 7001, "2026-11-06", 30000)
    c.append(("flete 1.pdf", f, lambda f=f: pdf(f, A), mag(f, codigo=36), "mal_cargada"))
    f = factura("flete", 6, 2, 7050, "2026-11-13", total=12100.0, receptor="cf")
    c.append(("flete cf.pdf", f, lambda f=f: pdf(f, A), mag(f, codigo=32), "mal_cargada"))
    f = factura("chapa", 1, 8, 45120, "2026-11-18", 500000, iibb=("CABA", 15000), vto="2026-12-18")
    c.append(("chapas.pdf", f, lambda f=f: pdf(f, A), None, "falta_cargar"))
    f = factura("chapa", 1, 8, 45177, "2026-11-20", 75000, vto="2026-12-20")
    c.append(("chapas fecha.pdf", f, lambda f=f: pdf(f, S, qr=False), mag(f, fecha="2026-11-02", vto="2026-12-02"), "mal_cargada"))
    f = factura("limpieza", 1, 1, 612, "2026-11-28", 90000)
    c.append(("limpieza noviembre.pdf", f, lambda f=f: escanear(pdf(f, S, qr=False), giro=-0.4), mag(f, nro="A 0001-00000621"), "revisar"))
    f = factura("cables", 3, 3, 455, "2026-11-22", 10000)
    c.append(("nota de credito cables.pdf", f, lambda f=f: pdf(f, A), mag(f), "ok"))
    f = factura("mono", 11, 2, 98, "2026-11-25", total=55000.0)
    c.append(("Pérez Juan Ejemplo - 25-11-2026.pdf", f, lambda f=f: pdf(f, A), mag(f, neto=0), "ok"))
    f = factura("luz", 1, 40, 998877, "2026-11-15", 120000, vto="2026-11-30")
    c.append(("luz.pdf", f, lambda f=f: pdf(f, A), mag(f), "mal_cargada"))                    # se carga dos veces en el export
    f = factura("luz", 1, 40, 990001, "2026-11-01", 118000, vto="2026-11-15")
    c.append((None, f, None, mag(f), "sin_archivo"))
    return c


COLUMNAS = [("cod", "Cód. Comprobante"), ("tipo", "Tipo Comprobante"), ("nro", "Nro. Comprobante"), ("fecha", "Fecha Emisión"), ("vto", "Fecha Vencimiento"), ("cuit", "CUIT"), ("razon", "Razón Social"),
            ("neto", "Neto Gravado"), ("iva21", "IVA 21%"), ("iva105", "IVA 10,5%"), ("exento", "Exento"), ("perc_iva", "Percepción IVA"), ("iibb", "Percepción IIBB"), ("jur", "Jurisdicción IIBB"), ("total", "Total")]


def planilla(filas, titulo, interno=True):
    import datetime as dt
    import io

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Listado"
    ws.append([titulo])
    ws.append([])
    ws.append((["Nro. Interno"] if interno else []) + [t for _k, t in COLUMNAS])
    for n, d in enumerate(filas):
        v = [dt.date.fromisoformat(d[k]) if k in ("fecha", "vto") and d[k] else (int(d[k]) if k == "cuit" else d[k]) for k, _t in COLUMNAS]
        ws.append(([50100 + n] if interno else []) + v)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def export_magnus():
    filas = []
    for _n, f, _pdf, m, _e in casos():
        if m:
            filas.append(m)
            if f["nro"] == 998877:
                filas.append(dict(m))
    return planilla(filas, "Facturas de proveedores · noviembre 2026 (DATOS INVENTADOS)")


def punteo():
    """Las facturas con percepción de IIBB del período: lo que se controla una vez por mes."""
    return planilla([m for _n, f, _p, m, _e in casos() if m and f["iibb"]], "Punteo IVA noviembre 2026 (DATOS INVENTADOS)", interno=False)


def crear(destino):
    destino = Path(destino)
    mes = destino / CARPETA
    mes.mkdir(parents=True, exist_ok=True)
    (destino / "2026-10 Octubre").mkdir(exist_ok=True)
    for nombre, _f, arma, _m, _e in casos():
        if nombre:
            (mes / nombre).write_bytes(arma())
    vacia = Pdf()
    vacia.pagina()
    (mes / "archivo sin datos.pdf").write_bytes(vacia.bytes())
    (destino / "export_magnus_prueba.xlsx").write_bytes(export_magnus())
    (destino / "punteo_iva_prueba.xlsx").write_bytes(punteo())
    return destino


if __name__ == "__main__":
    d = crear(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "facturas_prueba")
    print(f"Listo: facturas inventadas en {d}")
    print(f"  Carpeta para FACTURAS_ROOT: {d}")
    print(f"  CUIT de la empresa para Ajustes (inventado, solo para esta prueba): {EMPRESA['cuit']}")
