"""Cronos · pedidos de Magnus → proyecto → equipos → tareas prearmadas → subtareas.

  Pedido de Magnus (= proyecto de Cronos, con su código)
    └─ Equipo      (un renglón del pedido que diseña Ingeniería; de un tipo: Equipos, Bancos, Transformadores o Estándar)
         └─ Tarea  (las prearmadas del tipo: «1- ANALISIS», «3.2- TOPOGRAFICO»...)
              └─ Subtarea (la crea cualquier miembro en cualquier tarea: «3.2.1- ...»; hasta 6 niveles)

Todo se cronometra con el mismo cronómetro de siempre (una sola tarea corriendo por persona). El tiempo de una tarea con
subtareas se muestra también sumado (tarea + todas sus subtareas).

Los pedidos entran leyendo Magnus en SOLO LECTURA (magnus_pedidos.py): los que están en «Confirmado» (verde) crean el proyecto,
sus equipos y las tareas. Leer de nuevo nunca duplica ni borra nada: agrega lo nuevo y avisa lo que cambió.

Tipo de cada equipo: se aplica solo cuando hay evidencia del propio artículo (su Línea en Magnus o su código). Si solo se sabe por
el tipo de pedido, queda «sugerido» y una persona lo confirma con un clic. «Estándar» lo decide siempre Ingeniería.
No depende de FastAPI: se prueba solo (tests/test_cronos_equipos.py)."""
import json
import sqlite3

from . import cronos as C
from . import cronos_fijas as F
from . import magnus_pedidos as M
from . import plantillas_equipo as PE
from .db import connect
from .permissions import PermissionDenied, require

AUTO = F.AUTO
MAX_NIVEL = 6            # una subtarea puede colgar de otra hasta 6 niveles (3.2.1.1.1.1)


# ------------------------------------------------------------------ acceso
def _equipo(con, eid):
    e = con.execute("SELECT e.*, p.grupo_id, p.nombre AS proyecto, p.estado AS proyecto_estado FROM cr_equipos e "
                    "JOIN cr_proyectos p ON p.id=e.proyecto_id WHERE e.id=?", (eid,)).fetchone()
    if not e:
        raise LookupError("No existe ese equipo.")
    return e


def _tipo(v, vacio_ok=False):
    t = str(v or "").strip().lower()
    if not t and vacio_ok:
        return None
    if t not in PE.TIPOS:
        raise ValueError("Tipo de equipo inválido: tiene que ser " + ", ".join(PE.TIPOS.values()) + ".")
    return t


def _ahora():
    return C._iso(C.ahora())


# ------------------------------------------------------------------ tareas prearmadas
def generar_tareas(con, e, tipo):
    """Copia al equipo la lista de tareas de su tipo. Si ya las tiene, no las repite (y si alguna había quedado cancelada por un
    cambio de tipo anterior, la reactiva). Devuelve cuántas creó o reactivó."""
    ahora = _ahora()
    ids, n = {}, 0
    for pl in con.execute("SELECT * FROM cr_plantillas_equipo WHERE tipo=? AND activa=1 ORDER BY orden, id", (tipo,)).fetchall():
        padre = PE.padre_de(pl["numero"])
        existente = con.execute("SELECT id, estado FROM cr_tareas WHERE equipo_id=? AND plantilla_equipo_id=?", (e["id"], pl["id"])).fetchone()
        if existente:
            ids[pl["numero"]] = existente["id"]
            if existente["estado"] == "cancelada":
                con.execute("UPDATE cr_tareas SET estado='pendiente', actualizado_en=? WHERE id=?", (ahora, existente["id"]))
                n += 1
            continue
        cur = con.execute("INSERT INTO cr_tareas(proyecto_id,titulo,descripcion,estado,prioridad,creado_por,creado_en,actualizado_en,"
                          "equipo_id,padre_id,numero,plantilla_equipo_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (e["proyecto_id"], PE.titulo(pl["numero"], pl["nombre"]), "", "pendiente", "media", AUTO, ahora, ahora,
                           e["id"], ids.get(padre), pl["numero"], pl["id"]))
        ids[pl["numero"]] = cur.lastrowid
        n += 1
    return n


def _tareas_tocadas(con, eid):
    """Tareas del equipo que alguien ya trabajó (tienen tiempo, o un estado distinto de pendiente / cancelada)."""
    return con.execute("SELECT t.id, t.titulo FROM cr_tareas t WHERE t.equipo_id=? AND (t.estado NOT IN ('pendiente','cancelada') "
                       "OR EXISTS (SELECT 1 FROM cr_registros r WHERE r.tarea_id=t.id AND r.eliminado=0))", (eid,)).fetchall()


def _cancelar_tareas(con, eid):
    return con.execute("UPDATE cr_tareas SET estado='cancelada', actualizado_en=? WHERE equipo_id=? AND estado<>'cancelada'",
                       (_ahora(), eid)).rowcount


# ------------------------------------------------------------------ equipos
def _nuevo_equipo(con, u, pid, renglon, codigo, descripcion, cantidad, tipo, sugerido, motivo, linea, linea_desc, origen, por):
    ahora = _ahora()
    cur = con.execute("INSERT INTO cr_equipos(proyecto_id,renglon,codigo,descripcion,cantidad,tipo,tipo_sugerido,tipo_motivo,linea,linea_desc,"
                      "origen,creado_por,creado_en,actualizado_en) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (pid, renglon, codigo, descripcion, cantidad, tipo, sugerido, motivo, linea, linea_desc, origen, por, ahora, ahora))
    eid = cur.lastrowid
    n = generar_tareas(con, {"id": eid, "proyecto_id": pid}, tipo) if tipo else 0
    return eid, n


def crear_equipo(u, pid, codigo, descripcion="", cantidad=None, tipo=None):
    """Suma un equipo a mano a un proyecto (para pedidos que no vienen de Magnus, o un renglón que faltó)."""
    C._req(u)
    codigo = C._txt(codigo, "el código del equipo", 60, True)
    descripcion = C._txt(descripcion, "la descripción", 300)
    cantidad = C._num(cantidad, "la cantidad")
    tipo = _tipo(tipo, vacio_ok=True)
    con = connect()
    try:
        p = C._proyecto(con, pid)
        C._ver_grupo(con, u, p["grupo_id"])
        if p["estado"] in C.PROYECTO_CERRADO:
            raise ValueError(f"El proyecto está {C.ESTADOS_PROYECTO[p['estado']].lower()}: para sumarle equipos, primero cambiale el estado.")
        renglon = min(0, con.execute("SELECT COALESCE(MIN(renglon),0) FROM cr_equipos WHERE proyecto_id=?", (pid,)).fetchone()[0]) - 1
        eid, n = _nuevo_equipo(con, u, pid, renglon, codigo, descripcion, cantidad, tipo, None, "elegido a mano" if tipo else "", None, None,
                               "manual", u["email"])
        C._aud(con, u, "Agregó un equipo", "equipo", eid, despues={"codigo": codigo, "tipo": tipo}, grupo_id=p["grupo_id"], proyecto_id=pid)
        con.commit()
        return {"id": eid, "tareas": n}
    finally:
        con.close()


def elegir_tipo(u, eid, tipo, motivo=""):
    """Elige (o cambia) el tipo del equipo y le arma las tareas de ese tipo. Si ya tenía tareas de otro tipo, solo se puede cambiar
    mientras nadie las haya trabajado: las del tipo anterior quedan canceladas (no se borran)."""
    C._req(u)
    tipo = _tipo(tipo)
    motivo = C._txt(motivo, "el motivo", 300)
    con = connect()
    try:
        e = _equipo(con, eid)
        C._ver_grupo(con, u, e["grupo_id"])
        if e["descartado"]:
            raise ValueError("El equipo está descartado: restauralo para elegirle el tipo.")
        if e["proyecto_estado"] in C.PROYECTO_CERRADO:
            raise ValueError("El proyecto está cerrado.")
        if e["tipo"] == tipo:
            return {"ok": True, "sin_cambios": True}
        canceladas = 0
        if e["tipo"]:
            tocadas = _tareas_tocadas(con, eid)
            if tocadas:
                raise ValueError(f"No se puede cambiar el tipo: ya hay tiempo o avance en «{tocadas[0]['titulo']}»"
                                 + (f" y {len(tocadas) - 1} más" if len(tocadas) > 1 else "") + ". Si fue un error, pedile a Gerencia o Sistemas que corrijan los tiempos.")
            canceladas = _cancelar_tareas(con, eid)
        con.execute("UPDATE cr_equipos SET tipo=?, tipo_motivo=?, actualizado_en=? WHERE id=?",
                    (tipo, "elegido por " + u["email"], _ahora(), eid))
        n = generar_tareas(con, e, tipo)
        C._aud(con, u, "Eligió el tipo del equipo" if not e["tipo"] else "Cambió el tipo del equipo", "equipo", eid,
               antes={"tipo": e["tipo"]}, despues={"tipo": tipo, "tareas": n, "canceladas": canceladas}, motivo=motivo,
               grupo_id=e["grupo_id"], proyecto_id=e["proyecto_id"])
        con.commit()
        return {"ok": True, "tareas": n, "canceladas": canceladas}
    finally:
        con.close()


def descartar_equipo(u, eid, motivo=""):
    """Saca un renglón que no es de Ingeniería. Sus tareas quedan canceladas (si ya hay tiempo cargado, no se puede)."""
    C._req(u)
    motivo = C._txt(motivo, "el motivo", 300)
    con = connect()
    try:
        e = _equipo(con, eid)
        C._ver_grupo(con, u, e["grupo_id"])
        if e["descartado"]:
            return {"ok": True, "sin_cambios": True}
        if _tareas_tocadas(con, eid):
            raise ValueError("Este equipo ya tiene tiempo o avance cargado: no se puede descartar.")
        _cancelar_tareas(con, eid)
        con.execute("UPDATE cr_equipos SET descartado=1, actualizado_en=? WHERE id=?", (_ahora(), eid))
        C._aud(con, u, "Descartó el equipo", "equipo", eid, antes={"codigo": e["codigo"]}, motivo=motivo,
               grupo_id=e["grupo_id"], proyecto_id=e["proyecto_id"])
        con.commit()
        return {"ok": True}
    finally:
        con.close()


def restaurar_equipo(u, eid):
    C._req(u)
    con = connect()
    try:
        e = _equipo(con, eid)
        C._ver_grupo(con, u, e["grupo_id"])
        if not e["descartado"]:
            return {"ok": True, "sin_cambios": True}
        con.execute("UPDATE cr_equipos SET descartado=0, actualizado_en=? WHERE id=?", (_ahora(), eid))
        n = generar_tareas(con, e, e["tipo"]) if e["tipo"] else 0
        C._aud(con, u, "Restauró el equipo", "equipo", eid, despues={"codigo": e["codigo"]}, grupo_id=e["grupo_id"], proyecto_id=e["proyecto_id"])
        con.commit()
        return {"ok": True, "tareas": n}
    finally:
        con.close()


# ------------------------------------------------------------------ subtareas
def _nivel(con, t):
    n, actual, vistos = 1, t, set()
    while actual["padre_id"] and actual["id"] not in vistos:
        vistos.add(actual["id"])
        actual = con.execute("SELECT id, padre_id FROM cr_tareas WHERE id=?", (actual["padre_id"],)).fetchone()
        if not actual:
            break
        n += 1
    return n


def _siguiente_numero(con, equipo_id, padre):
    """Número que sigue entre las hijas de `padre` (o entre las tareas de primer nivel del equipo si padre es None)."""
    if padre is not None and not padre["numero"]:
        return None                                     # tarea manual sin número: la subtarea tampoco lleva
    prefijo = (padre["numero"] + ".") if padre is not None else ""
    if padre is not None:
        hermanas = con.execute("SELECT numero FROM cr_tareas WHERE padre_id=?", (padre["id"],)).fetchall()
    else:
        hermanas = con.execute("SELECT numero FROM cr_tareas WHERE equipo_id=? AND padre_id IS NULL", (equipo_id,)).fetchall()
    mayor = 0
    for h in hermanas:
        n = str(h["numero"] or "")
        if n.startswith(prefijo) and n[len(prefijo):].isdigit():
            mayor = max(mayor, int(n[len(prefijo):]))
    return f"{prefijo}{mayor + 1}"


def _insertar_tarea(con, u, p, equipo_id, padre, titulo, descripcion, responsable, vence, prioridad, estimado):
    if prioridad not in C.PRIORIDADES:
        raise ValueError("Prioridad inválida.")
    resp = None
    if responsable:
        resp = str(responsable).strip().lower()
        if not C._miembro(con, p["grupo_id"], resp):
            raise ValueError("El responsable tiene que ser miembro del grupo.")
    numero = _siguiente_numero(con, equipo_id, padre)
    ahora = _ahora()
    texto = f"{numero}- {titulo}" if numero else titulo
    cur = con.execute("INSERT INTO cr_tareas(proyecto_id,titulo,descripcion,estado,prioridad,responsable,vence,estimado_h,creado_por,creado_en,"
                      "actualizado_en,equipo_id,padre_id,numero) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (p["id"], texto, descripcion, "pendiente", prioridad, resp, vence.isoformat() if vence else None, estimado,
                       u["email"], ahora, ahora, equipo_id, padre["id"] if padre is not None else None, numero))
    tid = cur.lastrowid
    if resp:
        con.execute("INSERT INTO cr_derivaciones(tarea_id,de,para,por,en,nota) VALUES(?,?,?,?,?,?)",
                    (tid, None, resp, u["email"], ahora, "Asignada al crear la tarea"))
    return tid, texto, numero, resp


def crear_subtarea(u, tid, titulo, descripcion="", responsable=None, vence=None, prioridad="media", estimado_h=None):
    """Una subtarea cuelga de cualquier tarea (hasta 6 niveles). Su número sigue al de la tarea: bajo «3.2» sale «3.2.1», «3.2.2»..."""
    C._req(u)
    titulo = C._txt(titulo, "el título de la subtarea", 160, True)
    descripcion = C._txt(descripcion, "la descripción", 4000)
    vence = C._parse_date(vence, "fecha de entrega")
    estimado = C._num(estimado_h, "la estimación en horas")
    con = connect()
    try:
        padre = C._tarea(con, tid)
        C._ver_grupo(con, u, padre["grupo_id"])
        if padre["proyecto_estado"] in C.PROYECTO_CERRADO:
            raise ValueError("El proyecto está cerrado: para sumarle tareas, primero cambiale el estado.")
        if _nivel(con, padre) >= MAX_NIVEL:
            raise ValueError(f"Ya son {MAX_NIVEL} niveles de subtareas: no se pueden agregar más debajo de esta.")
        p = C._proyecto(con, padre["proyecto_id"])
        nuevo, texto, numero, resp = _insertar_tarea(con, u, p, padre["equipo_id"], padre, titulo, descripcion, responsable, vence,
                                                     prioridad or "media", estimado)
        C._aud(con, u, "Creó la subtarea", "tarea", nuevo, resp, despues={"titulo": texto, "de": padre["titulo"], "responsable": resp},
               grupo_id=p["grupo_id"], proyecto_id=p["id"], tarea_id=nuevo)
        con.commit()
        return {"id": nuevo, "titulo": texto, "numero": numero}
    finally:
        con.close()


def crear_tarea_equipo(u, eid, titulo, descripcion="", responsable=None, vence=None, prioridad="media", estimado_h=None):
    """Una tarea de primer nivel que no estaba en la lista del tipo (por ejemplo, un «7- ...»)."""
    C._req(u)
    titulo = C._txt(titulo, "el título de la tarea", 160, True)
    descripcion = C._txt(descripcion, "la descripción", 4000)
    vence = C._parse_date(vence, "fecha de entrega")
    estimado = C._num(estimado_h, "la estimación en horas")
    con = connect()
    try:
        e = _equipo(con, eid)
        C._ver_grupo(con, u, e["grupo_id"])
        if e["descartado"]:
            raise ValueError("El equipo está descartado.")
        if e["proyecto_estado"] in C.PROYECTO_CERRADO:
            raise ValueError("El proyecto está cerrado: para sumarle tareas, primero cambiale el estado.")
        p = C._proyecto(con, e["proyecto_id"])
        nuevo, texto, numero, resp = _insertar_tarea(con, u, p, eid, None, titulo, descripcion, responsable, vence, prioridad or "media", estimado)
        C._aud(con, u, "Creó la tarea", "tarea", nuevo, resp, despues={"titulo": texto, "equipo": e["codigo"]},
               grupo_id=p["grupo_id"], proyecto_id=p["id"], tarea_id=nuevo)
        con.commit()
        return {"id": nuevo, "titulo": texto, "numero": numero}
    finally:
        con.close()


# ------------------------------------------------------------------ cómo se ve: equipos con su árbol de tareas
def _sumar(nodo):
    nodo["segundos_total"] = nodo["segundos"] + sum(_sumar(h) for h in nodo["hijas"])
    return nodo["segundos_total"]


def armar_equipos(con, pid, tareas):
    """Equipos del proyecto, cada uno con sus tareas en árbol. `tareas`: las tareas del proyecto ya armadas por cronos._tarea_corta."""
    equipos = con.execute("SELECT * FROM cr_equipos WHERE proyecto_id=? ORDER BY descartado, CASE WHEN renglon>0 THEN 0 ELSE 1 END, ABS(renglon), id",
                          (pid,)).fetchall()
    por_equipo = {}
    for t in tareas:
        if t.get("equipo_id"):
            por_equipo.setdefault(t["equipo_id"], []).append(t)
    out = []
    for e in equipos:
        nodos = {t["id"]: dict(t, hijas=[]) for t in por_equipo.get(e["id"], [])}
        raiz = []
        for n in sorted(nodos.values(), key=lambda x: (PE.clave_orden(x.get("numero")) if x.get("numero") else [(2, "")], x["id"])):
            padre = nodos.get(n.get("padre_id"))
            (padre["hijas"] if padre else raiz).append(n)
        total = sum(_sumar(n) for n in raiz)
        vivas = [n for n in nodos.values() if n["estado"] != "cancelada"]
        out.append({"id": e["id"], "renglon": e["renglon"], "codigo": e["codigo"], "descripcion": e["descripcion"], "cantidad": e["cantidad"],
                    "tipo": e["tipo"], "tipo_nombre": PE.TIPOS.get(e["tipo"]), "tipo_codigo": PE.CODIGO_PLANILLA.get(e["tipo"]),
                    "tipo_sugerido": e["tipo_sugerido"], "tipo_sugerido_nombre": PE.TIPOS.get(e["tipo_sugerido"]), "tipo_motivo": e["tipo_motivo"],
                    "linea": e["linea"], "linea_desc": e["linea_desc"], "descartado": bool(e["descartado"]), "origen": e["origen"],
                    "segundos": total, "tareas": raiz, "tareas_total": len(vivas),
                    "tareas_hechas": sum(1 for n in vivas if n["estado"] == "completada")})
    return out


def plantillas(u):
    """Las tareas prearmadas de cada tipo (para mostrarlas)."""
    C._req(u)
    con = connect()
    try:
        out = []
        for tipo, nombre in PE.TIPOS.items():
            filas = con.execute("SELECT numero, nombre FROM cr_plantillas_equipo WHERE tipo=? AND activa=1 ORDER BY orden, id", (tipo,)).fetchall()
            out.append({"tipo": tipo, "nombre": nombre, "codigo": PE.CODIGO_PLANILLA[tipo],
                        "tareas": [{"numero": f["numero"], "nombre": f["nombre"], "titulo": PE.titulo(f["numero"], f["nombre"])} for f in filas]})
        return {"tipos": out}
    finally:
        con.close()


# ================================================================== leer los pedidos de Magnus
def _nombre_proyecto(ped_dev, interno, cliente):
    base = f"Pedido {ped_dev}" if ped_dev else f"Pedido int. {interno}"
    return (f"{base} · {cliente}" if cliente else base)[:120]


def _descripcion(p):
    partes = [f"Pedido de Magnus (Nº interno {p['interno']}" + (f", comprobante {p['comprobante']}" if p["comprobante"] is not None else "") + ")."]
    if p["observaciones"]:
        partes.append(p["observaciones"])
    return " ".join(partes)[:2000]


def _grupo_destino(con, u, res):
    nombre = M.settings.magnus_grupo
    g = con.execute("SELECT * FROM cr_grupos WHERE nombre=?", (nombre,)).fetchone()
    if g:
        if g["archivado"]:
            raise ValueError(f"El grupo «{nombre}» está archivado: desarchivalo o indicá otro en MAGNUS_GRUPO.")
        return g
    cur = con.execute("INSERT INTO cr_grupos(nombre,descripcion,area,archivado,creado_por,creado_en) VALUES(?,?,?,?,?,?)",
                      (nombre, "Pedidos de Magnus para Ingeniería de Producto.", "ingenieria", 0, u["email"], _ahora()))
    C._aud(con, u, "Creó el grupo", "grupo", cur.lastrowid, despues={"nombre": nombre, "origen": "Magnus"}, grupo_id=cur.lastrowid)
    res["grupo_creado"] = nombre
    return con.execute("SELECT * FROM cr_grupos WHERE id=?", (cur.lastrowid,)).fetchone()


def _equipo_desde_renglon(con, u, proyecto, p, r, res):
    sug, motivo, firme = M.sugerir_tipo(r["codigo"], p["comprobante"], r["linea"])
    tipo = sug if firme else None
    eid, n = _nuevo_equipo(con, u, proyecto["id"], r["renglon"], r["codigo"], r["descripcion"], r["cantidad"], tipo, sug, motivo, r["linea"],
                           r["linea_desc"], "magnus", AUTO)
    C._aud(con, u, "Agregó un equipo desde Magnus", "equipo", eid, despues={"codigo": r["codigo"], "tipo": tipo, "sugerido": sug, "motivo": motivo},
           grupo_id=proyecto["grupo_id"], proyecto_id=proyecto["id"])
    res["equipos_nuevos"] += 1
    res["tareas_nuevas"] += n
    if not tipo:
        res["sin_tipo"].append({"pedido": p["ped_dev"] or p["interno"], "codigo": r["codigo"], "sugerido": PE.TIPOS.get(sug), "motivo": motivo})
    return eid


def _crear_pedido(con, u, grupo, p, res):
    ahora = _ahora()
    nombre = _nombre_proyecto(p["ped_dev"], p["interno"], p["cliente"])
    try:
        cur = con.execute("INSERT INTO cr_proyectos(grupo_id,nombre,descripcion,cliente,estado,vence,tarifa,creado_por,creado_en,actualizado_en,origen,"
                          "magnus_interno,magnus_pedido,magnus_comprobante,magnus_estado,magnus_entrega,magnus_sync) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (grupo["id"], nombre, _descripcion(p), p["cliente"][:120], "planificado", p["entrega"], None, AUTO, ahora, ahora,
                           "magnus", p["interno"], p["ped_dev"], p["comprobante"], p["estado"], p["entrega"], ahora))
    except sqlite3.IntegrityError:                         # otra lectura lo creó justo antes (el INSERT fallido no deja nada hecho)
        return False
    pid = cur.lastrowid
    proyecto = {"id": pid, "grupo_id": grupo["id"]}
    C._aud(con, u, "Creó el proyecto desde Magnus", "proyecto", pid,
           despues={"nombre": nombre, "interno": p["interno"], "estado": p["estado"], "entrega": p["entrega"]}, grupo_id=grupo["id"], proyecto_id=pid)
    sin_tipo_antes = len(res["sin_tipo"])
    equipos = 0
    for r in p["renglones"]:
        if M.renglon_ignorado(r["codigo"], r["linea"]):
            res["renglones_ignorados"] += 1
            continue
        _equipo_desde_renglon(con, u, proyecto, p, r, res)
        equipos += 1
    res["proyectos_nuevos"] += 1
    res["nuevos"].append({"pedido": p["ped_dev"] or p["interno"], "interno": p["interno"], "cliente": p["cliente"], "equipos": equipos,
                          "sin_tipo": len(res["sin_tipo"]) - sin_tipo_antes})
    return True


def _actualizar_pedido(con, u, fila, p, res):
    ahora = _ahora()
    cambios, antes, despues = [], {}, {}

    def poner(campo, valor):
        if valor != fila[campo]:
            antes[campo], despues[campo] = fila[campo], valor

    if p["estado"] and p["estado"] != fila["magnus_estado"]:
        poner("magnus_estado", p["estado"])
        cambios.append(f"el estado en Magnus pasó de «{fila['magnus_estado']}» a «{p['estado']}»")
    if p["ped_dev"] and p["ped_dev"] != fila["magnus_pedido"]:
        poner("magnus_pedido", p["ped_dev"])
        if fila["nombre"] == _nombre_proyecto(fila["magnus_pedido"], fila["magnus_interno"], fila["cliente"]):      # el nombre no se tocó a mano
            poner("nombre", _nombre_proyecto(p["ped_dev"], p["interno"], fila["cliente"]))
        cambios.append("se completó el número de pedido")
    if p["comprobante"] is not None and p["comprobante"] != fila["magnus_comprobante"]:
        poner("magnus_comprobante", p["comprobante"])
    if p["entrega"] and p["entrega"] != fila["magnus_entrega"]:
        poner("magnus_entrega", p["entrega"])
        if fila["vence"] in (None, fila["magnus_entrega"]):                      # la fecha no se tocó a mano: se sigue a Magnus
            poner("vence", p["entrega"])
        cambios.append(f"la entrega pactada pasó a {p['entrega']}")
    if despues:
        sets = ", ".join(f"{k}=?" for k in despues)
        con.execute(f"UPDATE cr_proyectos SET {sets}, actualizado_en=? WHERE id=?", (*despues.values(), ahora, fila["id"]))
        C._aud(con, u, "Actualizó el proyecto desde Magnus", "proyecto", fila["id"], antes=antes, despues=despues, motivo="; ".join(cambios),
               grupo_id=fila["grupo_id"], proyecto_id=fila["id"])
    con.execute("UPDATE cr_proyectos SET magnus_sync=? WHERE id=?", (ahora, fila["id"]))
    # renglones: se agregan los nuevos; en los que ya están se siguen los cambios de código y de Línea (nunca se borra nada)
    cerrado = fila["estado"] in C.PROYECTO_CERRADO
    existentes = {e["renglon"]: e for e in con.execute("SELECT * FROM cr_equipos WHERE proyecto_id=? AND renglon>=0", (fila["id"],))}
    proyecto = {"id": fila["id"], "grupo_id": fila["grupo_id"]}
    nuevos = 0
    for r in p["renglones"]:
        if M.renglon_ignorado(r["codigo"], r["linea"]):
            continue
        e = existentes.get(r["renglon"])
        if e is None:
            if cerrado:
                res["avisos"].append(f"El pedido {p['ped_dev'] or p['interno']} tiene un renglón nuevo ({r['codigo']}) pero el proyecto está cerrado: no se agregó.")
                continue
            _equipo_desde_renglon(con, u, proyecto, p, r, res)
            nuevos += 1
            continue
        ant, nue = {}, {}
        if r["codigo"] != e["codigo"]:
            ant["codigo"], nue["codigo"] = e["codigo"], r["codigo"]
        if r["descripcion"] and r["descripcion"] != e["descripcion"]:
            ant["descripcion"], nue["descripcion"] = e["descripcion"], r["descripcion"]
        if r["cantidad"] is not None and r["cantidad"] != e["cantidad"]:
            ant["cantidad"], nue["cantidad"] = e["cantidad"], r["cantidad"]
        if r["linea"] and r["linea"] != e["linea"]:
            ant["linea"], nue["linea"] = e["linea"], r["linea"]
            nue["linea_desc"] = r["linea_desc"]
        if not e["tipo"] and not e["descartado"] and not cerrado:      # ahora hay evidencia del propio artículo (ej. llegó la Línea)
            sug, motivo, firme = M.sugerir_tipo(r["codigo"], p["comprobante"], r["linea"] or e["linea"])
            if firme:
                nue["tipo"], nue["tipo_sugerido"], nue["tipo_motivo"] = sug, sug, motivo
        if nue:
            sets = ", ".join(f"{k}=?" for k in nue)
            con.execute(f"UPDATE cr_equipos SET {sets}, actualizado_en=? WHERE id=?", (*nue.values(), ahora, e["id"]))
            if nue.get("tipo"):
                res["tareas_nuevas"] += generar_tareas(con, e, nue["tipo"])
            C._aud(con, u, "Actualizó el equipo desde Magnus", "equipo", e["id"], antes=ant, despues=nue,
                   motivo="Magnus cambió el código del renglón" if "codigo" in nue else "",
                   grupo_id=fila["grupo_id"], proyecto_id=fila["id"])
            res["equipos_actualizados"] += 1
            if "codigo" in nue:
                res["avisos"].append(f"Pedido {p['ped_dev'] or p['interno']}: Magnus cambió el código {e['codigo']} → {r['codigo']}.")
    if despues or nuevos:
        res["proyectos_actualizados"] += 1
        res["actualizados"].append({"pedido": p["ped_dev"] or p["interno"], "interno": p["interno"], "cambios": cambios, "equipos_nuevos": nuevos})


def sincronizar(u, simular=False, origen=None):
    """Lee los pedidos de Magnus (solo lectura) y arma en Cronos lo que falte. Con simular=True muestra qué haría y no guarda nada."""
    require(u, "crono_magnus")
    try:
        pedidos, info = M.leer_pedidos(origen)
    except M.PedidosError as e:
        _registrar(u, origen or M.fuente_configurada() or "—", simular, False, {"error": str(e)})
        raise ValueError(str(e))
    res = {"simulado": bool(simular), "origen": info["origen"], "fuente": info["fuente"], "fuente_actualizada": info.get("actualizado"),
           "leidos": info["pedidos"], "renglones_leidos": info["renglones"], "elegibles": 0, "omitidos_estado": 0, "omitidos_comprobante": 0, "omitidos_antiguos": 0,
           "proyectos_nuevos": 0, "proyectos_actualizados": 0, "equipos_nuevos": 0, "equipos_actualizados": 0, "tareas_nuevas": 0,
           "renglones_ignorados": 0, "nuevos": [], "actualizados": [], "sin_tipo": [], "avisos": list(info["avisos"]),
           "estados": M.settings.magnus_estados, "comprobantes": sorted(M.settings.magnus_comprobantes)}
    if info.get("listado"):
        res["listado"] = info["listado"]
    con = connect()
    try:
        grupo = None
        for p in pedidos:
            fila = con.execute("SELECT * FROM cr_proyectos WHERE magnus_interno=?", (p["interno"],)).fetchone()
            elegible = M.estado_ok(p) and M.comprobante_ok(p)
            if fila is None:
                if not M.estado_ok(p):
                    res["omitidos_estado"] += 1
                    continue
                if not M.comprobante_ok(p):
                    res["omitidos_comprobante"] += 1
                    continue
                if not M.fecha_ok(p):
                    res["omitidos_antiguos"] += 1
                    continue
                res["elegibles"] += 1
                grupo = grupo or _grupo_destino(con, u, res)
                if not _crear_pedido(con, u, grupo, p, res):                     # lo creó otra lectura a la vez: se trata como existente
                    fila = con.execute("SELECT * FROM cr_proyectos WHERE magnus_interno=?", (p["interno"],)).fetchone()
                    _actualizar_pedido(con, u, fila, p, res)
            else:
                res["elegibles"] += 1 if elegible else 0
                _actualizar_pedido(con, u, fila, p, res)
        if simular:
            con.rollback()
        else:
            con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    _registrar(u, info["origen"], simular, True, {k: res[k] for k in ("leidos", "elegibles", "proyectos_nuevos", "proyectos_actualizados",
                                                                      "equipos_nuevos", "tareas_nuevas")} | {"sin_tipo": len(res["sin_tipo"])})
    return res


def _registrar(u, origen, simular, ok, resumen):
    con = connect()
    try:
        con.execute("INSERT INTO cr_sync(en,por,origen,simulado,ok,resumen) VALUES(?,?,?,?,?,?)",
                    (_ahora(), u["email"], origen, 1 if simular else 0, 1 if ok else 0, json.dumps(resumen, ensure_ascii=False)))
        con.execute("DELETE FROM cr_sync WHERE id NOT IN (SELECT id FROM cr_sync ORDER BY id DESC LIMIT 200)")
        con.commit()
    finally:
        con.close()


def estado_magnus(u):
    """Cómo está configurado y cuándo se leyó Magnus por última vez."""
    require(u, "crono_magnus")
    con = connect()
    try:
        nombres = C._nombres(con)
        ult = [{"en": r["en"], "por": nombres.get(r["por"], r["por"]), "origen": r["origen"], "simulado": bool(r["simulado"]), "ok": bool(r["ok"]),
                "resumen": json.loads(r["resumen"] or "{}")} for r in con.execute("SELECT * FROM cr_sync ORDER BY id DESC LIMIT 10")]
        sin_tipo = con.execute("SELECT COUNT(*) FROM cr_equipos WHERE tipo IS NULL AND descartado=0 AND origen='magnus'").fetchone()[0]
        s = M.settings
        return {"fuente": M.fuente_configurada(), "archivo": s.magnus_pedidos or None, "listado": s.magnus_listado or None,
                "sql": bool(s.magnus_sql_conn), "vista": s.magnus_sql_vista, "estados": s.magnus_estados, "comprobantes": sorted(s.magnus_comprobantes),
                "ignorar": s.magnus_ignorar, "lineas_ignorar": sorted(s.magnus_lineas_ignorar), "desde": s.magnus_desde or None, "refresh_min": s.magnus_refresh, "grupo": s.magnus_grupo, "equipos_sin_tipo": sin_tipo,
                "ultima": next((x for x in ult if x["ok"] and not x["simulado"]), None), "historial": ult}
    finally:
        con.close()
