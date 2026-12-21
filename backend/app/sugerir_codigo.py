"""Sugerir el código de un artículo a partir de su DESCRIPCIÓN, con las reglas de los instructivos de codificación (I.FP02, módulo `codificacion.py`).

Solo SUGIERE: una persona de Ingeniería valida y da de alta. Nunca inventa: si la descripción no trae un dato que el instructivo pide, no arma el código;
dice qué falta y muestra el formato. Todo código que arma pasa por `codificacion.generar` (que lo valida con la regla de su familia).

    sugerir(detalle, existentes=None) -> {"codigo", "familia", "instructivo", "como", "falta", "supuestos", "formato", "existe", "avisos"}
    aviso_familia(codigo, detalle)    -> texto si el código propuesto por otro medio (Magnus) es de otra familia que la que dice la descripción, o no cumple su regla.

`existentes` = códigos que ya hay en Magnus (sirve para el N.º cronológico de los transformadores y para avisar si el código armado ya existe).
"""
import re
import unicodedata

from . import codificacion as cod

_CORR_LETRA = {v: k for k, v in cod.CORRIENTE.items()}
_TENSION_LETRA = {"12": "1", "24": "2", "48": "3", "110": "4", "220": "5"}
_BAT = {v.split(" ")[0]: k for k, v in cod.TIPO_BATERIA.items() if k not in ("X", "Y")}      # «KPL» -> A, ...


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)
    return re.sub(r"\s+", " ", t).strip()


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _entero(x):
    return str(int(x)) if x is not None and float(x) == int(x) else None


def _tension_cc(t, rotulo=r"(?:VCC|VDC|V\s*CC|V\s*DC)"):
    m = re.search(r"(\d{2,3})\s*" + rotulo, t)
    return _TENSION_LETRA.get(m.group(1)) if m else None


def _amperes(t):
    m = re.search(r"(\d{1,3})(?:\.0)?\s*A\b(?!\s*H)", t)
    return int(m.group(1)) if m else None


def _kva(t):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(KVA|VA)\b", t)
    if not m:
        return None
    v = float(m.group(1))
    return v / 1000 if m.group(2) == "VA" else v


def _potencia_k(kva):
    """1500 VA -> 1K5 · 500 VA -> 0K5 · 2000 VA -> 2K · 35 VA -> 0K035 (regla I.FP02.08.B)."""
    ent = int(kva)
    dec = f"{kva - ent:.3f}".split(".")[1].rstrip("0")
    return f"{ent}K{dec}"


def _res(familia, como="", **kw):
    f = cod.POR_ID.get(familia)
    r = {"codigo": "", "familia": familia, "instructivo": f["instructivo"] if f else "", "formato": f["formato"] if f else "", "como": como,
         "falta": [], "supuestos": [], "avisos": [], "existe": False}
    r.update(kw)
    return r


def _armar(familia, valores, falta, supuestos, existentes, como):
    """Con los valores reunidos arma el código (si no falta nada) y lo valida con el motor de reglas."""
    r = _res(familia, como, falta=list(falta), supuestos=list(supuestos))
    if falta:
        return r
    try:
        g = cod.generar(familia, valores)
    except ValueError as e:
        r["falta"].append(str(e))
        return r
    if not g["valido"]:
        r["avisos"].append("El código armado no cumple la regla: " + " ".join(g["errores"]))
        return r
    r["codigo"] = g["codigo"]
    r["avisos"] += g["avisos"]
    if existentes is not None and g["codigo"] in existentes:
        r["existe"] = True
        r["avisos"].append("Ese código YA existe en Magnus: no hace falta darlo de alta.")
    return r


# ------------------------------------------------------------------------------------------------------------------ familias
def _cargador(t, existentes):
    if not re.search(r"\bCARGADOR(ES)?\b", t):
        return None
    rd = bool(re.search(r"\bRD\b|\bDIGITAL\b", t))
    trif = "TRIFASIC" in t
    mono = "MONOFASIC" in t
    if not (trif or mono) or (trif and mono):
        return None
    falta, sup, v = [], [], {}
    if rd:
        fam, v["modelo"] = "RD", "RDT" if trif else "RDM"
    else:
        analog = "ANALOGIC" in t
        inteligente = "INTELIGENTE" in t or "DIGITAL" in t
        if analog == inteligente:
            falta.append("Si es inteligente (RIT/RIM) o analógico (RAT/RAM): la descripción no lo dice")
            v["modelo"] = ""
        else:
            v["modelo"] = ("RIT" if trif else "RIM") if inteligente else ("RAT" if trif else "RAM")
        fam = "RC"
    tension = _tension_cc(t) or _TENSION_LETRA.get((re.search(r"\b(12|24|48|110|220)\s*V\b", t) or [None, ""])[1])
    amp = _amperes(t)
    letra = _CORR_LETRA.get(amp) if amp else None
    cad = "2" if re.search(r"DOBLE CADENA|\bCD\b", t) else "1" if re.search(r"SIMPLE CADENA|CADENA SIMPLE|\bCS\b", t) else "0" if re.search(r"SIN CADENA|\bSC\b", t) else None
    ver = "M" if "LIVIANO" in t or "LIVIANA" in t else "A" if "PESAD" in t else None
    for val, nombre in ((tension, "Tensión de salida (12, 24, 48, 110 o 220 V)"), (letra, "Corriente de salida (5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 90, 100, 150, 200, 250 o 300 A)"),
                        (cad, "Cadenas de diodos (simple, doble o sin cadena)"), (ver, "Gabinete: liviano o pesado (define la versión)")):
        if not val:
            falta.append(nombre + ": la descripción no lo dice")
    if not falta:
        v.update(tension=tension, corriente=letra, cadenas=cad, version=ver)
        if not rd and re.search(r"CON BATERIAS? (DENTRO|INTERNAS?)|BATERIAS? INTERNAS?", t):
            v["bat"] = "B"
        sup.append("Revisión A (producto nuevo)")
        sup.append("Sin sufijo -IP/comunicación/MPL/alarmas (equipo estándar): si lleva Ethernet, MPL, otro IP o alarmas, hay que agregarlo")
    return _armar(fam, v, falta, sup, existentes, "Cargador " + ("RD" if rd else "RC") + " armado con tensión, corriente, cadenas y gabinete de la descripción")


def _banco(t, existentes):
    if "BANCO" not in t or "BATERIA" not in t:
        return None
    falta, sup, v = [], [], {}
    tipo = "EV" if "ESCALONADO VERTICAL" in t else "E" if "ESCALONAD" in t else "G" if "GABINETE" in t else "P" if "PLANO" in t else "V" if "VERTICAL" in t else None
    bat = next((k for nom, k in _BAT.items() if re.search(r"\b" + re.escape(nom) + r"\b", t)), None)
    ah = re.search(r"(\d{1,3})\s*AH\b", t)
    cant = re.search(r"(\d{1,3})\s*(?:BATERIAS|CELDAS|ELEMENTOS|UNIDADES)\b", t) or re.search(r"\bX\s*(\d{1,3})\b", t)
    for val, nombre in ((tipo, "Tipo de banco (escalonado, con gabinete, plano, vertical)"), (bat, "Tipo de batería (KPL, KPM, KPH, CS, CFP, 6FM, CRE, LFPV, GNL, CFPV, LP, SBM, GNM, KBG, KBL)"),
                        (ah, "Capacidad por batería (Ah)"), (cant, "Cantidad de baterías")):
        if not val:
            falta.append(nombre + ": la descripción no lo dice")
    if not falta:
        v.update(tipo=tipo, bateria=bat, ah=ah.group(1), cantidad=cant.group(1), version="B" if "BANDEJA" in t else "A")
        sup.append("Versión " + v["version"] + (" (con bandeja antiderrame)" if v["version"] == "B" else " (estándar)") + " y revisión A (producto nuevo)")
    return _armar("BB", v, falta, sup, existentes, "Banco de baterías armado con tipo, batería, Ah y cantidad de la descripción")


def _inversor(t, existentes):
    if "INVERSOR" not in t or "CARGADOR" in t:
        return None
    trif, mono = "TRIFASIC" in t, "MONOFASIC" in t
    if trif == mono:
        return None
    falta, sup, v = [], [], {}
    sal = re.search(r"(110|220|380)\s*(?:VCA|VAC|V\s*CA)", t)
    ent = _tension_cc(t)
    kva = _kva(t)
    ver = "A" if re.search(r"ETHERNET|TCP", t) else "B" if re.search(r"RS ?485|MODBUS", t) else "C" if "SNMP" in t else None
    for val, nombre in ((sal, "Tensión de salida en CA (110, 220 o 380 V)"), (ent, "Tensión de entrada en CC"), (kva, "Potencia (1 a 10 kVA)"),
                        (ver, "Comunicación (Ethernet, RS485 Modbus o SNMP: define la versión)")):
        if not val:
            falta.append(nombre + ": la descripción no lo dice")
    if kva is not None and (kva != int(kva) or not 1 <= kva <= 10):
        falta.append("Potencia: el instructivo solo prevé de 1 a 10 kVA enteros")
    if not falta:
        v.update(modelo="INT" if trif else "INM", salida={"110": "A", "220": "B", "380": "C"}[sal.group(1)], entrada=ent, potencia=str(int(kva)), version=ver)
        sup.append("Revisión A (producto nuevo)")
    return _armar("INV", v, falta, sup, existentes, "Inversor armado con salida, entrada, potencia y comunicación de la descripción")


def _choque(t, existentes):
    if not re.search(r"\bCHOQUE\b", t):
        return None
    falta, sup, v = [], [], {}
    mh = re.search(r"(\d+(?:\.\d+)?)\s*M\s*(?:H|HY)\b", t)
    amp = _amperes(t)
    if not mh:
        falta.append("Inductancia en mH: la descripción no la dice")
    if not amp:
        falta.append("Corriente en A: la descripción no la dice")
    if mh:
        ent, _, dec = mh.group(1).partition(".")
        ind = f"{int(ent)}M{dec}".rjust(4, "0") if int(ent) else f"0M{dec}"
        if len(ind) != 4:
            falta.append("Inductancia: no entra en los 4 caracteres que pide el instructivo")
        else:
            v["inductancia"] = ind
    if not falta:
        v.update(corriente=str(amp), version="A")
        sup.append("Versión A y revisión A (producto nuevo)")
    return _armar("CH", v, falta, sup, existentes, "Choque armado con inductancia (mH) y corriente (A) de la descripción")


def _modulo_diodo_acople(t, existentes):
    if not re.search(r"DIODO DE ACOPLE|MODULO DIODO", t):
        return None
    falta, sup, v = [], [], {}
    amp = _amperes(t)
    emp = "SF" if "SEMIFONDO" in t or "SEMI FONDO" in t else "P" if re.search(r"\bPISO\b", t) else None
    if not amp:
        falta.append("Corriente en A: la descripción no la dice")
    if not emp:
        falta.append("Emplazamiento (semifondo o piso): la descripción no lo dice")
    if not falta:
        v.update(corriente=str(amp), emplazamiento=emp, version="A")
        sup.append("Versión A y revisión A (producto nuevo)")
    return _armar("MDA", v, falta, sup, existentes, "Módulo de diodo de acople armado con corriente y emplazamiento de la descripción")


def _modulo_rectificador(t, existentes):
    if not re.search(r"MODULO RECTIFICADOR", t):
        return None
    falta, sup, v = [], [], {}
    semi, total = "SEMI" in t, "TOTALMENTE" in t
    trif, mono = "TRIFASIC" in t, "MONOFASIC" in t
    amps = re.findall(r"(\d{1,3})\s*A\b", t)
    if semi == total:
        falta.append("Si es semicontrolado o totalmente controlado: la descripción no lo dice o lo dice dos veces")
    if trif == mono:
        falta.append("Si es trifásico o monofásico: la descripción no lo dice")
    if len(set(amps)) != 1:
        falta.append("Corriente en A (un solo valor): la descripción no la trae o trae más de una")
    if not falta:
        v.update(corriente=amps[0], tipo=("S" if semi else "T") + ("T" if trif else "M"), version="A")
        sup.append("Versión A y revisión A (producto nuevo)")
    return _armar("MRC", v, falta, sup, existentes, "Módulo rectificador armado con tipo y corriente de la descripción")


_TRAFOS = (("AUTOTRANSFORMADOR", "MONOFASIC", "ATM"), ("AUTOTRANSFORMADOR", "TRIFASIC", "ATT"), ("AISLACION", "TRIFASIC", "TAT"), ("AISLACION", "MONOFASIC", "TAM"),
           ("TOROIDAL", "", "TOR"), ("MANDO Y POTENCIA", "", "TMP"), ("MANDO MULTITENSION", "", "TMM"), ("MEDICION DE TENSION", "", "TMV"))


def _transformador(t, existentes):
    if "TRANSFORMADOR" not in t:
        return None
    modelo = next((m for a, b, m in _TRAFOS if a in t and (not b or b in t)), None)
    if not modelo:                                  # transformador de corriente, de pulsos, etc.: no es de los modelos del instructivo, no se opina
        return None
    falta, sup, v = [], [], {}
    kva = _kva(t)
    if kva is None:
        falta.append("Potencia en VA o kVA: la descripción no la dice")
    elif kva > 650:
        falta.append("Potencia: el instructivo fija 650 kVA como máximo de diseño")
    if not falta:
        pot = _potencia_k(kva)
        if existentes is None:
            falta.append("N.º cronológico: hay que mirar el último código de ese modelo y potencia en Magnus y sumar 1")
        else:
            try:
                v["crono"] = cod.siguiente_cronologico(modelo, pot, existentes)
            except ValueError as e:
                falta.append(str(e))
        v.update(modelo=modelo, potencia=pot, version="A")
        sup.append("Cronológico = el siguiente libre en Magnus (a confirmar al darlo de alta)")
        sup.append("Versión A y revisión A (producto nuevo)")
    return _armar("TRAFO", v, falta, sup, existentes, "Transformador armado con modelo y potencia de la descripción")


_SIN_INSTRUCTIVO = (
    (r"\bPLACA\b", "PMT_", "placa electrónica: el instructivo no tiene regla; en Magnus las placas llevan el prefijo PMT_"),
    (r"\bGABINETE\b", "GAB", "gabinete: no tiene regla en los instructivos; en Magnus lleva el prefijo GAB"),
    (r"\bSERIGRAFIA\b", "SERR", "serigrafía: no tiene regla en los instructivos; en Magnus lleva el prefijo SER"),
)

_FAMILIAS = (_cargador, _banco, _inversor, _choque, _modulo_diodo_acople, _modulo_rectificador, _transformador)


def sugerir(detalle, existentes=None):
    """Código sugerido para un artículo según su descripción. Nunca devuelve un código sin que la descripción alcance para armarlo."""
    t = _norm(detalle)
    if not t:
        return _res("", "Sin descripción: no hay con qué sugerir un código.")
    ex = None if existentes is None else {c.strip() for c in existentes}
    for f in _FAMILIAS:
        r = f(t, ex)
        if r is not None:
            return r
    for pat, pref, txt in _SIN_INSTRUCTIVO:
        if re.search(pat, t):
            vec = sorted(c.strip() for c in (ex or ()) if c.strip().startswith(pref))[:3]
            return _res("", "Es una " + txt + "." + (" Códigos parecidos que ya existen: " + ", ".join(vec) + "." if vec else ""), vecinos=vec)
    return _res("", "Los instructivos no tienen una regla para este tipo de artículo (parece un componente comprado): se usa el código del fabricante, "
                    "como en los demás componentes de Magnus.")


def aviso_familia(codigo, detalle):
    """Control de un código que se propone por otro camino (por ejemplo el de Magnus parecido a la descripción): ¿es de la familia que dice la descripción y cumple su regla?"""
    c = (codigo or "").strip()
    if not c:
        return ""
    lec = cod.leer(c)
    esperado = sugerir(detalle)["familia"]
    if esperado and lec["familia"] and lec["familia"] != esperado:
        return f"La descripción corresponde a la familia {esperado}, pero el código propuesto es de {lec['familia']}: revisar."
    if lec["familia"] and not lec["valido"]:
        return "El código propuesto no cumple la regla del instructivo: " + " ".join(lec["errores"])
    return ""
