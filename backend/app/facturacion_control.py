"""Facturación · comparación entre las facturas reales (lo que leyó facturacion_leer.py) y lo cargado en Magnus (facturacion_magnus.py). Son cuentas puras: no toca archivos ni la base.

Cada comprobante queda en UN estado:
  falta_cargar  hay factura y no está en Magnus            mal_cargada  está en los dos y algún dato no coincide
  sin_archivo   está en Magnus y no hay factura            revisar      no se puede asegurar (dato dudoso o que no se pudo leer): lo mira una persona
  ilegible      no se pudo identificar qué factura es      ok           todo lo que se pudo comparar coincide
  no_factura    remitos, recibos, órdenes de compra…

Regla de oro: solo se dice «mal cargada» con un dato FIRME (del QR, del texto del PDF, o de un escaneo cuya cuenta cierra). Un número dudoso va a «revisar»."""
import datetime as dt
import re

from .facturacion_leer import CLASES, cuit_lindo, hay_factura, llano, nombre_jur, numero_lindo
from .facturacion_magnus import partes

ESTADOS = {"falta_cargar": "Falta cargar en Magnus", "mal_cargada": "Mal cargada", "revisar": "Para revisar", "sin_archivo": "En Magnus, sin archivo", "ilegible": "No se pudo leer",
           "ok": "Bien cargada", "no_factura": "No es una factura"}
ORDEN = list(ESTADOS)
CAMPOS = {"cargas": "Veces cargada", "numero": "Número", "cuit": "Proveedor (CUIT)", "codigo": "Código de comprobante", "letra": "Letra", "fecha": "Fecha de emisión", "vto": "Vencimiento",
          "neto": "Neto gravado", "iva": "IVA", "iibb": "Percepción de IIBB", "perc_iva": "Percepción de IVA", "perc_gan": "Percepción de Ganancias", "exento": "Exento / no gravado", "total": "Total"}
AJUSTES = {"cuit_propio": "", "nombres_propios": "SERVELEC", "codigo_propio": 32, "codigo_otros": 36, "tolerancia": 1.0}


def pesos(v):
    if v is None:
        return "—"
    s = f"{abs(v):,.2f}".replace(",", "·").replace(".", ",").replace("·", ".")
    return ("-" if v < 0 else "") + "$ " + s


def dia(f):
    return "/".join(reversed(f.split("-"))) if f else "—"


def nombres_rx(aj):
    ns = [llano(x).strip() for x in re.split(r"[;,\n]", str(aj.get("nombres_propios") or "")) if x.strip()]
    return re.compile(r"(?<![A-Z])(?:" + "|".join(re.escape(n) for n in ns) + r")(?![A-Z])") if ns else None


def a_nombre_de(d, aj):
    """(«propio» | «cf» | «otro» | None, explicación, ¿firme?) según a quién se hizo la factura."""
    r, rx = d["receptor"], nombres_rx(aj)
    propio = aj.get("cuit_propio") or ""
    nombra = bool(rx and (rx.search(llano(r["nombre"])) or rx.search(llano(d.get("texto") or ""))))
    if r["doc_tipo"] in (80, 86) and r["doc_nro"] and int(r["doc_nro"]):
        if propio:
            return ("propio", f"a nombre de la empresa (CUIT {cuit_lindo(propio)}, según el QR)", True) if r["doc_nro"] == propio else \
                ("otro", f"a nombre de otro CUIT ({cuit_lindo(r['doc_nro'])}, según el QR)", True)
        if nombra:
            return "propio", "a nombre de la empresa", True
        return None, f"a nombre del CUIT {cuit_lindo(r['doc_nro'])}: cargá el CUIT de la empresa en Ajustes para saber si es el propio", False
    if r["doc_tipo"] is not None:                    # 99 consumidor final, 96 DNI…
        if nombra:
            return "cf", "el QR dice consumidor final, aunque la factura nombra a la empresa", False
        return ("cf", "a consumidor final (según el QR)", True) if r["doc_tipo"] == 99 or not (r["doc_nro"] and int(r["doc_nro"])) else ("otro", "a nombre de una persona (según el QR)", True)
    if (propio and propio in d["cuits"]) or nombra:
        return "propio", "a nombre de la empresa", True
    if r["cf"]:
        return "cf", "a consumidor final", not d["ocr"]
    if r["nombre"]:
        return "otro", f"a nombre de «{r['nombre'][:50]}»", not d["ocr"]
    return None, "no se pudo leer a nombre de quién está", False


def completar(d, aj):
    """Termina de identificar al emisor cuando el papel no lo dice solo: el CUIT propio nunca es el del proveedor, y si queda uno solo en la hoja, es ese."""
    propio = aj.get("cuit_propio") or ""
    otros = [c for c in d["cuits"] if c != propio]
    if d["cuit"] and propio and d["cuit"] == propio and d["fuentes"].get("cuit") not in ("qr", "barra"):
        d = dict(d, cuit=None)
    if d["cuit"] is None and propio and len(otros) == 1:
        d = dict(d, cuit=otros[0], fuentes=dict(d["fuentes"], cuit="ocr" if d["ocr"] else "texto"))
    rx = nombres_rx(aj)
    if d["razon"] and rx and rx.search(llano(d["razon"])):         # tomó el nombre del cliente como si fuera el del proveedor
        d = dict(d, razon=None)
    return d


def _firme(d, campo):
    s = d["fuentes"].get(campo)
    if s in ("qr", "barra"):
        return True
    if d["cierra"] is False and campo in ("neto", "iva", "iva_total", "iibb", "perc_iva", "perc_gan", "nogravado", "exento"):
        return False                                 # la cuenta no cierra: algún importe se leyó mal o falta, no se puede acusar un error
    if d["ocr"] or s == "ocr":
        return campo in ("neto", "iva", "iva_total", "iibb", "perc_iva", "perc_gan", "total") and d["cierra"] is True
    return s == "texto" or d["cierra"] is True


def comparar(m, d, aj, tiene=None):
    """Lista de campos comparados [{campo, que, magnus, factura, estado: ok|mal|revisar|info, detalle}] entre lo cargado (m) y la factura real (d)."""
    tol = float(aj.get("tolerancia") or 1)
    tiene = set(tiene) if tiene is not None else {"codigo", "fecha", "vto", "cuit", "neto", "iva_total", "iva", "iibb", "jur", "total", "perc_iva", "perc_gan", "exento", "nogravado", "letra"}
    out = []
    leido = "leído de un escaneo: confirmalo mirando la factura"

    def pon(campo, est, mag, fac, det=""):
        out.append({"campo": campo, "que": CAMPOS[campo], "magnus": mag, "factura": fac, "estado": est, "detalle": det})
    if m.get("veces", 1) > 1:
        pon("cargas", "mal", f"{m['veces']} veces", "1 vez", "Está cargada más de una vez en Magnus" + (f" (filas {', '.join(map(str, m['filas'][:6]))} del export)" if m.get("filas") else "") + ".")
    # número y proveedor
    if m["nro"] != d["nro"] or (m["pv"] is not None and d["pv"] is not None and m["pv"] != d["pv"]):
        pon("numero", "mal" if _firme(d, "nro") else "revisar", numero_lindo(m["pv"], m["nro"]), numero_lindo(d["pv"], d["nro"]), "El número cargado no es el de la factura." if _firme(d, "nro") else leido)
    else:
        pon("numero", "ok", numero_lindo(m["pv"], m["nro"]), numero_lindo(d["pv"], d["nro"]))
    if m.get("cuit") and d["cuit"]:
        ig = m["cuit"] == d["cuit"]
        pon("cuit", "ok" if ig else "mal" if d["fuentes"].get("cuit") in ("qr", "barra") else "revisar", cuit_lindo(m["cuit"]), cuit_lindo(d["cuit"]), "" if ig else "El proveedor cargado no es el que emitió la factura.")
    elif m.get("cuit_mal"):
        pon("cuit", "revisar", m["cuit_mal"], cuit_lindo(d["cuit"]) or "—", "El CUIT cargado no es válido (falla el dígito verificador).")
    # código 32 / 36: solo para facturas
    if "codigo" in tiene and m["clase"] == "F" and d["clase"] in ("F", None):
        quien, por, firme = a_nombre_de(d, aj)
        cp, co = int(aj["codigo_propio"]), int(aj["codigo_otros"])
        esp = {"propio": cp, "cf": co, "otro": co}.get(quien)
        if esp is None:
            pon("codigo", "revisar", str(m["codigo"] or "—"), "¿?", por[:1].upper() + por[1:] + ".")
        elif m["codigo"] == esp:
            pon("codigo", "ok", str(m["codigo"]), str(esp), por[:1].upper() + por[1:] + ".")
        else:
            pon("codigo", "mal" if firme and m["codigo"] in (cp, co) else "revisar", str(m["codigo"] or "—"), str(esp), f"Está {por}: corresponde el código {esp}.")
    if m["letra"] and d["letra"]:
        ig = m["letra"] == d["letra"]
        pon("letra", "ok" if ig else "mal" if _firme(d, "letra") else "revisar", m["letra"], d["letra"], "" if ig else "La letra no coincide.")
    # fechas
    if "fecha" in tiene:
        if d["fecha"] is None:
            pon("fecha", "revisar", dia(m["fecha"]), "no se pudo leer", "")
        elif m["fecha"] is None:
            pon("fecha", "mal", "vacía", dia(d["fecha"]), "Falta la fecha de emisión en Magnus.")
        else:
            ig = m["fecha"] == d["fecha"]
            pon("fecha", "ok" if ig else "mal" if _firme(d, "fecha") else "revisar", dia(m["fecha"]), dia(d["fecha"]), "" if ig else "" if _firme(d, "fecha") else leido)
    if "vto" in tiene:
        if d["vto"] is None:
            pon("vto", "info", dia(m["vto"]), "no figura", "La factura no dice vencimiento (o no se pudo leer).")
        elif m["vto"] is None:
            pon("vto", "mal" if _firme(d, "vto") else "revisar", "vacío", dia(d["vto"]), "Falta el vencimiento en Magnus.")
        else:
            ig, contado = m["vto"] == d["vto"], d["vto"] == d["fecha"]           # vence el mismo día que se emitió: puede ser contado o puede haberse tomado la otra fecha
            pon("vto", "ok" if ig else "mal" if _firme(d, "vto") and not contado else "revisar", dia(m["vto"]), dia(d["vto"]),
                "" if ig else "El vencimiento leído es el mismo día de la emisión: confirmalo mirando la factura." if contado and _firme(d, "vto") else "" if _firme(d, "vto") else leido)
    # importes. En dólares se compara en pesos con la cotización de la factura (o la de Magnus) y margen de 1 %
    k, margen = 1.0, tol
    if d["moneda"] not in ("PES", "ARS", "") and m.get("moneda") != "DOL":
        k = d["ctz"] if d["ctz"] and d["ctz"] > 1 else (m.get("ctz") if m.get("ctz") and m["ctz"] > 1 else None)
        if k is None:
            pon("total", "revisar", pesos(m["total"]), f"{d['moneda']} {d['total']:,.2f}" if d["total"] else "—", "La factura está en otra moneda y no dice la cotización: compará los importes a mano.")
            return out
        margen = max(tol, abs(d["total"] or 0) * k * 0.01)

    def importe(campo, clave, vacio_ok=True, faltante="no se pudo leer"):
        if clave not in tiene:
            return
        a, b = abs(m.get(clave) or 0), d.get(clave)
        if b is None:
            if a > tol:
                if d["cierra"]:
                    pon(campo, "mal", pesos(a), "no figura", "La factura no tiene ese importe.")
                else:
                    pon(campo, "revisar", pesos(a), faltante, "No se pudo leer ese importe en la factura.")
            return
        b = b * k
        ig = abs(a - b) <= margen
        if ig and not a and vacio_ok:
            return
        pon(campo, "ok" if ig else "mal" if _firme(d, clave) else "revisar", pesos(m.get(clave)), pesos(b), "" if ig else f"Diferencia de {pesos(round(a - b, 2))}." if _firme(d, clave) else leido)
    sin_iva = d["letra"] in ("B", "C")               # B y C no discriminan IVA: no hay crédito fiscal
    m_iva = abs(m["iva_total"]) if m.get("iva_total") is not None else abs(sum(m["iva"].values()))
    if sin_iva:
        if ("iva_total" in tiene or "iva" in tiene) and m_iva > tol:
            pon("iva", "mal" if _firme(d, "letra") else "revisar", pesos(m_iva), pesos(0), f"Es una factura {d['letra']}: no discrimina IVA, no corresponde cargar crédito fiscal.")
    else:
        importe("neto", "neto")
        if "iva_total" in tiene or "iva" in tiene:
            b = d["iva_total"]
            if b is None:
                if m_iva > tol:
                    pon("iva", "mal" if d["cierra"] else "revisar", pesos(m_iva), "no figura" if d["cierra"] else "no se pudo leer", "")
            else:
                b *= k
                firme = _firme(d, "iva_total")
                da = ", ".join(f"{a.replace('.', ',')} %: {pesos(v * k)}" for a, v in d["iva"].items())
                ma = ", ".join(f"{a.replace('.', ',')} %: {pesos(v)}" for a, v in m["iva"].items())
                malas = [a for a in set(m["iva"]) | set(d["iva"]) if abs(abs(m["iva"].get(a, 0)) - d["iva"].get(a, 0) * k) > margen] if m["iva"] and d["iva"] else []
                if abs(m_iva - b) > margen:
                    det = f"Diferencia de {pesos(round(m_iva - b, 2))}."
                    if d["neto"] and d["iva"]:
                        det += f" En la factura es {da}."
                    pon("iva", "mal" if firme else "revisar", ma or pesos(m_iva), da or pesos(b), det if firme else leido)
                elif malas:
                    pon("iva", "mal" if firme else "revisar", ma, da, "El total de IVA coincide pero está en otra alícuota." if firme else leido)
                elif b or m_iva:
                    pon("iva", "ok", ma or pesos(m_iva), da or pesos(b))
    _iibb(m, d, tiene, k, margen, pon, leido)
    importe("perc_iva", "perc_iva")
    importe("perc_gan", "perc_gan")
    if "total" in tiene:
        if d["total"] is None:
            pon("total", "revisar", pesos(m["total"]), "no se pudo leer", "")
        elif m["total"] is None:
            pon("total", "mal", "vacío", pesos(d["total"] * k), "Falta el total en Magnus.")
        else:
            a, b = abs(m["total"]), d["total"] * k
            ig = abs(a - b) <= margen
            pon("total", "ok" if ig else "mal" if _firme(d, "total") else "revisar", pesos(m["total"]), pesos(b), "" if ig else f"Diferencia de {pesos(round(a - b, 2))}." if _firme(d, "total") else leido)
            if ig and {"neto", "total"} <= tiene and ("iva_total" in tiene or "iva" in tiene) and not sin_iva and m.get("neto") is not None:
                dif = round(a - partes(m), 2)
                if min(abs(dif), abs(round(dif - abs(m.get("otros") or 0), 2))) > margen and not any(c["estado"] == "mal" for c in out) and {"iibb", "perc_iva"} <= tiene:
                    pon("total", "revisar", pesos(m["total"]), pesos(b), f"El total está bien, pero la suma de lo cargado en Magnus no da ese total (faltan {pesos(dif)}).")
    return out


def _iibb(m, d, tiene, k, margen, pon, leido):
    if "iibb" not in tiene:
        if d["iibb"]:
            pon("iibb", "revisar", "no viene en el export", _txt_iibb(d["iibb"], k), "La factura trae percepción de IIBB y el export no tiene esa columna: controlá la jurisdicción a mano.")
        return
    ms = {}
    for x in m["iibb"]:
        ms[x["jur"]] = round(ms.get(x["jur"], 0) + abs(x["importe"]), 2)
    ms = {j: v for j, v in ms.items() if v > 0.01}
    ds = {}
    for x in d["iibb"]:
        ds[x["jur"]] = round(ds.get(x["jur"], 0) + x["importe"] * k, 2)
    tm, td, firme = round(sum(ms.values()), 2), round(sum(ds.values()), 2), _firme(d, "iibb")
    a, b = _txt_dic(ms) or "sin percepción", _txt_dic(ds) or "sin percepción"
    if not ms and not ds:
        if d["letra"] in ("A", "M") and d["diferencia"] and d["diferencia"] > margen:
            pon("iibb", "revisar", a, "¿?", f"En la factura hay {pesos(d['diferencia'])} de otros conceptos que no se pudieron identificar: fijate si es una percepción.")
        return
    if not ds:
        return pon("iibb", "mal" if d["cierra"] else "revisar", a, b if d["cierra"] else "no se pudo leer", "La factura no tiene percepción de IIBB." if d["cierra"] else "No encontré la percepción en la factura.")
    if not ms:
        return pon("iibb", "mal" if firme else "revisar", a, b, "La factura trae percepción de IIBB y en Magnus no está cargada." if firme else leido)
    if abs(tm - td) > margen:
        jm, jd = set(ms) - {None}, set(ds) - {None}
        extra = " Además, la jurisdicción no coincide." if jm and jd and jm != jd else ""
        return pon("iibb", "mal" if firme else "revisar", a, b, f"Diferencia de {pesos(round(tm - td, 2))}.{extra}" if firme else leido)
    if None in ds:
        return pon("iibb", "revisar", a, b, "El importe coincide, pero la factura no aclara la jurisdicción (o no se pudo leer).")
    if None in ms:
        return pon("iibb", "revisar", a, b, "El importe coincide, pero en el export no figura la jurisdicción: tiene que ser " + " y ".join(nombre_jur(j) for j in ds) + ".")
    if set(ms) != set(ds) or any(abs(ms[j] - ds[j]) > margen for j in ds):
        # el nombre de una provincia no se confunde al reconocer un escaneo, así que alcanza con que el importe coincida
        return pon("iibb", "mal", a, b, "La jurisdicción está mal: en la factura es " + " y ".join(nombre_jur(j) for j in ds) + ".")
    pon("iibb", "ok", a, b)


def _txt_dic(x):
    return " + ".join(f"{nombre_jur(j)}: {pesos(v)}" for j, v in x.items())


def _txt_iibb(xs, k=1):
    return " + ".join(f"{nombre_jur(x['jur'])}: {pesos(x['importe'] * k)}" for x in xs)


# ------------------------------------------------------------------ emparejar
def _dist(a, b):
    """Cuántos dígitos cambian entre dos números (contando dos cifras dadas vuelta como un solo error)."""
    a, b = str(a), str(b)
    if len(a) == len(b):
        dif = [i for i in range(len(a)) if a[i] != b[i]]
        if len(dif) == 2 and dif[1] == dif[0] + 1 and a[dif[0]] == b[dif[1]] and a[dif[1]] == b[dif[0]]:
            return 1
        return len(dif)
    p, g = sorted((a, b), key=len)
    return 1 if len(g) - len(p) == 1 and any(g[:i] + g[i + 1:] == p for i in range(len(g))) else 9


def _dias(a, b):
    return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days) if a and b else None


def _parecen(a, b):
    """¿Dos razones sociales son la misma? (comparten una palabra propia)"""
    vacias = {"SRL", "SA", "SAS", "SACI", "SACIF", "DE", "LA", "EL", "LOS", "LAS", "Y", "E", "HIJOS", "CIA", "COMPANIA", "ARGENTINA", "INDUSTRIAL", "COMERCIAL", "SERVICIOS", "DEL"}
    pa, pb = ({w for w in re.findall(r"[A-Z0-9]{3,}", llano(x).replace(".", "")) if w not in vacias} for x in (a, b))
    return bool(pa & pb)


def _igual_total(m, d, tol):
    if m.get("total") is None or d.get("total") is None:
        return False
    k = d["ctz"] if d["moneda"] not in ("PES", "ARS", "") and d.get("ctz") and m.get("moneda") != "DOL" else 1
    return abs(abs(m["total"]) - d["total"] * k) <= (tol if k == 1 else abs(m["total"]) * 0.01)


def emparejar(ms, ds, tol=1.0):
    """[(i, j, cómo)]: qué factura de Magnus (i) corresponde a qué factura real (j). De lo más seguro a lo menos seguro; cada una se usa una sola vez."""
    pares, um, ud = [], set(), set()

    def pasada(como, cond, clave_m, clave_d):
        idx = {}
        for j, d in enumerate(ds):
            if j not in ud and (c := clave_d(d)) is not None:
                idx.setdefault(c, []).append(j)
        cand = []
        for i, m in enumerate(ms):
            if i in um or (c := clave_m(m)) is None:
                continue
            js = [j for j in idx.get(c, []) if cond(m, ds[j])]
            if js:
                cand.append((i, js))
        for i, js in cand:                           # si hay dos posibles no se adivina, salvo que solo una quede con el mismo total
            js = [j for j in js if j not in ud]
            if len(js) > 1:
                js = [j for j in js if _igual_total(ms[i], ds[j], tol)] or js
            if len(js) == 1 and sum(1 for i2, js2 in cand if i2 not in um and js2 == js) == 1:
                pares.append((i, js[0], como))
                um.add(i)
                ud.add(js[0])

    def clase(d):
        return d["clase"] or "F"

    def pv_ok(m, d):
        return m["pv"] is None or d["pv"] is None or m["pv"] == d["pv"]
    pasada("exacta", lambda m, d: clase(d) == m["clase"] and pv_ok(m, d), lambda m: (m["cuit"], m["nro"]) if m["cuit"] else None, lambda d: (d["cuit"], d["nro"]) if d["cuit"] else None)
    # sin CUIT de un lado: mismo número y además mismo total o nombre parecido
    pasada("numero", lambda m, d: pv_ok(m, d) and clase(d) == m["clase"] and not (m["cuit"] and d["cuit"]) and (_igual_total(m, d, tol) or _parecen(m["razon"], d["razon"]) or (m["cuit"] and m["cuit"] in d["cuits"])),
           lambda m: m["nro"], lambda d: d["nro"])
    # otro CUIT, pero mismo punto de venta, número y total
    pasada("otro_cuit", lambda m, d: m["pv"] is not None and m["pv"] == d["pv"] and _igual_total(m, d, tol), lambda m: m["nro"], lambda d: d["nro"])
    # mismo proveedor y número, otro punto de venta o cargada con otro tipo (factura / nota de crédito)
    pasada("otro_pv", lambda m, d: True, lambda m: (m["cuit"], m["nro"]) if m["cuit"] else None, lambda d: (d["cuit"], d["nro"]) if d["cuit"] else None)

    def mismo_prov(m, d):
        return (m["cuit"] == d["cuit"]) if m["cuit"] and d["cuit"] else _parecen(m["razon"], d["razon"]) or bool(m["cuit"] and m["cuit"] in d["cuits"])
    # el número está mal tipeado: mismo proveedor, mismo total y número casi igual
    pasada("numero_mal", lambda m, d: mismo_prov(m, d) and _igual_total(m, d, tol) and _dist(m["nro"], d["nro"]) <= 2, lambda m: 0, lambda d: 0)
    # mismo proveedor, mismo total y misma fecha, pero otro número: probablemente es la misma, lo confirma una persona
    pasada("probable", lambda m, d: mismo_prov(m, d) and _igual_total(m, d, tol) and _dias(m["fecha"], d["fecha"]) == 0, lambda m: 0, lambda d: 0)
    return pares


def _quien(m, d, provs):
    c = (d or {}).get("cuit") or (m or {}).get("cuit") or ""
    return c, (provs or {}).get(c) or (m or {}).get("razon") or (d or {}).get("razon") or (cuit_lindo(c) if c else "Proveedor sin identificar")


def _resumen_doc(d):
    r = {k: d.get(k) for k in ("clase", "letra", "pv", "nro", "fecha", "vto", "cuit", "razon", "neto", "iva", "iva_total", "iibb", "perc_iva", "perc_gan", "total", "moneda", "ocr", "cierra")}
    return r


def _item(estado, m, d, campos, provs, nota="", archivo=None):
    c, nom = _quien(m, d, provs)
    b = d or m or {}
    return {"estado": estado, "cuit": c, "proveedor": nom, "clase": b.get("clase"), "letra": b.get("letra"), "pv": b.get("pv") if b.get("pv") is not None else (m or {}).get("pv"), "nro": b.get("nro"),
            "comprobante": (CLASES.get(b.get("clase") or "F", "Factura") + (" " + b["letra"] if b.get("letra") else "") + " " + numero_lindo(b.get("pv"), b.get("nro"))) if b.get("nro") else "Sin identificar",
            "fecha": b.get("fecha"), "total": (d or {}).get("total") if d and d.get("total") is not None else (m or {}).get("total"), "moneda": b.get("moneda") or "PES",
            "campos": campos, "mal": [x["campo"] for x in campos if x["estado"] == "mal"], "dudas": [x["campo"] for x in campos if x["estado"] == "revisar"], "nota": nota,
            "archivo": archivo or (d or {}).get("archivo") or "", "paginas": (d or {}).get("paginas") or [], "otras_copias": (d or {}).get("copias") or [], "filas_magnus": (m or {}).get("filas") or [],
            "magnus": {k: v for k, v in m.items() if k not in ("iva_total",)} | {"iva_total": m.get("iva_total")} if m else None, "factura": _resumen_doc(d) if d else None}


def cruzar(magnus, archivos, aj, periodo="", provs=None, fuera=None):
    """El control completo. `magnus` = lo que devuelve facturacion_magnus.leer; `archivos` = [{"rel", "nombre", "docs", "error", "sin_ocr"}]; `fuera` = documentos ya leídos de OTRAS carpetas (para decir
    «el archivo está en otra carpeta»). Devuelve {"items": [...], "resumen": {...}, "avisos": [...]}."""
    ms, tiene = magnus["facturas"], magnus["tiene"]
    tol = float(aj.get("tolerancia") or 1)
    ds, items, vistos = [], [], {}
    for a in archivos:
        if a.get("error"):
            items.append(_item("ilegible", None, None, [], provs, a["error"], a["rel"]))
            continue
        for d in a["docs"]:
            d = dict(completar(d, aj), archivo=a["rel"], copias=[])
            if d["clase"] == "OTRO" or d["clase"] == "REC":
                items.append(_item("no_factura", None, d, [], provs, f"Parece {CLASES[d['clase']].lower()}: no entra en el control."))
            elif not hay_factura(d):
                n = "La hoja es un escaneo y falta el programa de OCR (Tesseract) para leerla." if a.get("sin_ocr") else "No se pudo identificar el número o el proveedor. Abrilo y controlalo a mano."
                items.append(_item("ilegible", None, d, [], provs, n))
            else:
                k = (d["cuit"] or llano(d["razon"] or ""), d["clase"], d["pv"], d["nro"])
                if k in vistos and vistos[k]["archivo"] != a["rel"]:
                    vistos[k]["copias"].append(a["rel"])
                    continue
                vistos[k] = d
                ds.append(d)
    pares = emparejar(ms, ds, tol)
    um, ud = {i for i, _j, _c in pares}, {j for _i, j, _c in pares}
    for i, j, como in pares:
        cs = comparar(ms[i], ds[j], aj, tiene)
        if como in ("probable",):
            for c in cs:
                if c["campo"] == "numero" and c["estado"] == "mal":
                    c["estado"], c["detalle"] = "revisar", "Mismo proveedor, fecha y total, pero otro número: ¿es la misma factura mal cargada, o son dos distintas?"
        if ms[i]["clase"] != (ds[j]["clase"] or "F"):
            cs.insert(0, {"campo": "letra", "que": "Tipo", "magnus": CLASES[ms[i]["clase"]], "factura": CLASES[ds[j]["clase"]], "estado": "mal", "detalle": "El tipo de comprobante cargado no es el de la factura."})
        est = "mal_cargada" if any(c["estado"] == "mal" for c in cs) else "revisar" if any(c["estado"] == "revisar" for c in cs) else "ok"
        items.append(_item(est, ms[i], ds[j], cs, provs))
    ileg = [it for it in items if it["estado"] == "ilegible" and it["archivo"]]
    fuera_idx = {}
    for d in fuera or []:
        fuera_idx.setdefault(d["nro"], []).append(d)
    for i, m in enumerate(ms):
        if i in um:
            continue
        nota = ""
        x = next((x for x in fuera_idx.get(m["nro"], []) if (m["cuit"] and m["cuit"] == x["cuit"]) or (not (m["cuit"] and x["cuit"]) and _igual_total(m, x, tol))), None)
        if x:
            nota = f"El archivo está en otra carpeta: {x['archivo']}"
        else:                                        # ¿alguno de los que no se pudieron leer lleva ese número en el nombre?
            h = next((it for it in ileg if m["nro"] >= 100 and any(int(t) == m["nro"] for t in re.findall(r"\d{3,8}", it["archivo"].rsplit("/", 1)[-1]))), None)
            if h:
                nota = f"Puede ser «{h['archivo'].rsplit('/', 1)[-1]}», que no se pudo leer: el nombre tiene ese número."
        cs = [{"campo": "cargas", "que": CAMPOS["cargas"], "magnus": f"{m['veces']} veces", "factura": "—", "estado": "mal", "detalle": "Está cargada más de una vez en Magnus."}] if m.get("veces", 1) > 1 else []
        items.append(_item("sin_archivo", m, None, cs, provs, nota))
    for j, d in enumerate(ds):
        if j not in ud:
            nota = ""
            if periodo and d["fecha"] and d["fecha"][:7] != periodo:
                nota = f"La factura es del {dia(d['fecha'])}: puede estar cargada en otro período."
            items.append(_item("falta_cargar", None, d, [], provs, nota))
    items.sort(key=lambda x: (ORDEN.index(x["estado"]), llano(x["proveedor"]), x["fecha"] or "", x["nro"] or 0))
    cuenta = {e: sum(1 for x in items if x["estado"] == e) for e in ORDEN}
    por_campo = {}
    for x in items:
        if x["estado"] == "mal_cargada":
            for c in dict.fromkeys(x["mal"]):
                por_campo[c] = por_campo.get(c, 0) + 1
    resumen = {"estados": cuenta, "por_campo": por_campo, "en_magnus": len(ms), "facturas": len(ds), "archivos": len(archivos),
               "importe_falta": round(sum((-1 if x["clase"] == "NC" else 1) * (x["total"] or 0) for x in items if x["estado"] == "falta_cargar" and x["moneda"] in ("PES", "ARS")), 2),
               "escaneadas": sum(1 for d in ds if d["ocr"]), "repetidos": sum(len(d["copias"]) for d in ds)}
    avisos = list(magnus.get("avisos") or [])
    if magnus.get("faltan"):
        avisos.append("El export no trae (o no reconocí) estas columnas, así que eso no se controla: " + ", ".join(magnus["faltan"]) + ".")
    if any(a.get("sin_ocr") for a in archivos):
        n = sum(1 for a in archivos if a.get("sin_ocr"))
        avisos.append(f"Hay {n} archivo{'s' if n != 1 else ''} escaneado{'s' if n != 1 else ''} y esta PC no tiene el programa de OCR (Tesseract): de esos solo se usa lo que dice el código QR.")
    if not aj.get("cuit_propio"):
        avisos.append("Falta cargar el CUIT de la empresa en Ajustes: sin eso, el control del código 32/36 se basa solo en el nombre que figura en la factura.")
    return {"items": items, "resumen": resumen, "avisos": avisos}
