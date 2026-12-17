"""Pase de VERDE a AZUL de pedidos de Magnus, con autorización humana.

Verde = pedido autorizado en Magnus; azul = pedido abierto, o sea que pasa a producción. Pasarlo impacta en Magnus y es riesgoso:
por eso el portal NO lo hace solo y, por ahora, NO escribe nada en Magnus. Lo que hace:

  1. Lee los pedidos en verde de Magnus (solo lectura, magnus_pedidos.py).
  2. Para cada equipo del pedido busca la carpeta del producto y lee su lista de materiales (ldm.py, solo lectura) con la
     regla de colores de las FILAS de la lista:
        blanco          = definido y comprable
        amarillo        = insumo comercial que Abastecimiento tiene que codificar en Magnus
        naranja         = sin definir: trabajo de Ingeniería (prioridad)
     - todo blanco ......................... el pedido puede pasar
     - blanco + amarillo ................... puede pasar, y se propone una tarea a Abastecimiento (plazo PASE_AZUL_PLAZO_DIAS)
     - cualquier fila naranja .............. NO pasa y se avisa a Ingeniería
     - sin carpeta / sin lista / ilegible .. NO pasa (no hay nada que verificar) o queda «a revisar» si la lista está en Google Sheets
  3. Guarda una PROPUESTA (tabla pase_azul) y avisa a n8n (que puede mandarla a Slack con un botón que abre la pantalla del portal).
  4. Una persona de Ingeniería, Gerencia o Sistemas la autoriza o la rechaza en el portal. Al autorizar se vuelve a verificar todo
     (si algo cambió desde la propuesta, no se autoriza). Quedan registrados quién, cuándo y con qué detalle.
  5. Pasarlo a azul en Magnus sigue siendo manual hasta que Softech/Airsat dé acceso a su API y Nico habilite la escritura.
     Cuando el pedido deja de estar en verde en Magnus, la propuesta autorizada se marca «aplicada».

No depende de FastAPI: se prueba solo (tests/test_pase_azul.py)."""
import hashlib
import json
import time

from . import ldm, magnus_api
from . import magnus_pedidos as M
from . import services
from .config import settings
from .db import connect
from .permissions import require

ESTADOS_ABIERTOS = ("pendiente", "bloqueado", "revisar")
ORDEN_PASE = {"pasa": 0, "pasa_con_tarea": 1, "revisar": 2, "bloquea": 3}


def _ahora():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ------------------------------------------------------------------ evaluación de un pedido
def _evaluar_renglon(idx, ren, cache):
    """{codigo, descripcion, cantidad, pase, motivo, carpeta, archivo, filas, blanco, amarillo, naranja, otro, detalle_amarillo, detalle_naranja}"""
    codigo = ren["codigo"]
    out = {"renglon": ren["renglon"], "codigo": codigo, "descripcion": ren.get("descripcion") or "", "cantidad": ren.get("cantidad"),
           "pase": "bloquea", "motivo": "", "carpeta": "", "archivo": "", "filas": 0, "blanco": 0, "amarillo": 0, "naranja": 0, "otro": 0,
           "detalle_amarillo": [], "detalle_naranja": []}
    coincid, aviso = ldm.carpeta_de_codigo(idx, codigo)
    if not coincid:
        out["motivo"] = "No se encontró la carpeta del producto en la documentación: no hay lista de materiales para verificar."
        return out
    if len(coincid) > 1:
        out["pase"] = "revisar"
        out["motivo"] = "Hay más de una carpeta posible para este código: " + "; ".join(str(c[2]) for c in coincid[:3])
        return out
    fam, nombre, carpeta = coincid[0]
    out["carpeta"] = str(carpeta)
    clave = str(carpeta)
    if clave not in cache:
        cache[clave] = ldm.escanear_producto(fam, nombre, carpeta)
    f = cache[clave]
    out["archivo"] = f["archivo"]
    if f["estado"] == "leida":
        out.update({k: f[k] for k in ("filas", "blanco", "amarillo", "naranja", "otro")})
        out["pase"] = f["pase"] if f["pase"] in ORDEN_PASE else "revisar"
        out["motivo"] = f["detalle"] + (f" ({aviso})" if aviso else "")
        m = f.get("muestra") or {}
        out["detalle_amarillo"], out["detalle_naranja"] = list(m.get("amarillo", [])), list(m.get("naranja", []))
    elif f["estado"] == "solo_google_sheets":
        out["pase"], out["motivo"] = "revisar", "La lista está en Google Sheets y el portal todavía no puede leerla: la revisa una persona."
    elif f["estado"] in ("ilegible", "sin_filas"):
        out["pase"], out["motivo"] = "revisar", f["detalle"] or "No se pudo leer la lista de materiales."
    else:
        out["pase"], out["motivo"] = "bloquea", f["detalle"] or "El producto no tiene lista de materiales."
    return out


def evaluar_pedido(p, idx, cache=None):
    """Propuesta de un pedido de Magnus (dict de magnus_pedidos). No toca la base."""
    cache = {} if cache is None else cache
    rens, ignorados = [], []
    for r in p["renglones"]:
        if M.renglon_ignorado(r["codigo"], r.get("linea")):
            ignorados.append(r["codigo"])
            continue
        rens.append(_evaluar_renglon(idx, r, cache))
    if not rens:
        pase, motivo = "revisar", "El pedido no tiene equipos de Ingeniería para verificar (todos los renglones son servicios, repuestos o similares)."
    else:
        pase = max((r["pase"] for r in rens), key=lambda x: ORDEN_PASE[x])
        motivo = {"pasa": "Todas las listas de materiales están completas (todo blanco).",
                  "pasa_con_tarea": "Se puede pasar; hay insumos en amarillo que Abastecimiento tiene que codificar en Magnus.",
                  "revisar": "No se pudo verificar todo: una persona tiene que revisar los equipos marcados.",
                  "bloquea": "No se puede pasar: hay filas naranja (o falta la lista de materiales). Ingeniería tiene que resolverlo."}[pase]
    tareas = []
    if pase in ("pasa_con_tarea",):
        tareas = [{"para": "Abastecimiento", "codigo": r["codigo"], "filas_amarillas": r["amarillo"], "plazo_dias": settings.pase_plazo_dias,
                   "detalle": r["detalle_amarillo"][:10]} for r in rens if r["amarillo"]]
    firma_base = json.dumps([pase] + [[r["codigo"], r["pase"], r["filas"], r["blanco"], r["amarillo"], r["naranja"], r["otro"], r["archivo"]]
                                      for r in rens], ensure_ascii=False)
    return {"interno": p["interno"], "numero": p.get("ped_dev") or "", "cliente": p.get("cliente") or "", "comprobante": p.get("comprobante"),
            "estado_magnus": p.get("estado") or "", "entrega": p.get("entrega"), "pase": pase, "motivo": motivo, "equipos": rens,
            "ignorados": ignorados, "tareas_abastecimiento": tareas, "firma": hashlib.sha1(firma_base.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]}


def _elegibles(origen=None):
    pedidos, info = M.leer_pedidos(origen)
    return [p for p in pedidos if M.estado_ok(p) and M.comprobante_ok(p) and M.fecha_ok(p)], info


def _estado_de(pase):
    return {"pasa": "pendiente", "pasa_con_tarea": "pendiente", "bloquea": "bloqueado", "revisar": "revisar"}[pase]


# ------------------------------------------------------------------ leer pedidos de Magnus y proponer
def evaluar(u, simular=False, origen=None):
    """Lee Magnus (solo lectura) y arma o actualiza las propuestas. Con simular=True no guarda ni avisa."""
    require(u, "pase_evaluar")
    try:
        pedidos, info = _elegibles(origen)
    except M.PedidosError as e:
        raise ValueError(str(e))
    root = settings.docs_root
    if not root.exists():
        raise ValueError(f"No se encuentra la carpeta de documentación ({root}): no se puede verificar ninguna lista de materiales.")
    idx = ldm.indice_productos(root)
    cache = {}
    res = {"simulado": bool(simular), "leidos": info["pedidos"], "en_verde": len(pedidos), "nuevas": [], "actualizadas": [], "sin_cambios": 0,
           "cerradas": 0, "aplicadas": 0, "avisos": list(info.get("avisos", []))}
    con = connect()
    try:
        vistos = set()
        for p in pedidos:
            vistos.add(p["interno"])
            prop = evaluar_pedido(p, idx, cache)
            ultima = con.execute("SELECT * FROM pase_azul WHERE interno=? ORDER BY id DESC LIMIT 1", (p["interno"],)).fetchone()
            if ultima and ultima["firma"] == prop["firma"] and ultima["estado"] != "reemplazado":
                res["sin_cambios"] += 1                 # igual que la última vez (aunque la hayan rechazado: no se vuelve a pedir)
                continue
            item = {"interno": p["interno"], "pedido": prop["numero"], "cliente": prop["cliente"], "pase": prop["pase"]}
            (res["actualizadas"] if ultima else res["nuevas"]).append(item)
            if simular:
                continue
            if ultima and ultima["estado"] in ESTADOS_ABIERTOS:
                con.execute("UPDATE pase_azul SET estado='reemplazado', decidido=?, decidido_por=?, nota=? WHERE id=?",
                            (_ahora(), u["email"], "cambió la documentación: se armó una propuesta nueva", ultima["id"]))
            cur = con.execute("INSERT INTO pase_azul(interno,numero,cliente,estado,pase,firma,propuesta,creado,creado_por) VALUES(?,?,?,?,?,?,?,?,?)",
                              (p["interno"], prop["numero"], prop["cliente"], _estado_de(prop["pase"]), prop["pase"], prop["firma"],
                               json.dumps(prop, ensure_ascii=False), _ahora(), u["email"]))
            accion = {"pasa": "Propuso pase a azul", "pasa_con_tarea": "Propuso pase a azul", "bloquea": "Pase a azul bloqueado",
                      "revisar": "Pase a azul requiere revisión"}[prop["pase"]]
            services.audit(con, u["email"], accion, f"pase#{cur.lastrowid}", f"Pedido {prop['numero'] or p['interno']} · {prop['cliente']}: {prop['motivo']}")
        if not simular:
            for r in con.execute("SELECT id, interno, estado FROM pase_azul WHERE estado IN ('pendiente','bloqueado','revisar','autorizado')").fetchall():
                if r["interno"] in vistos:
                    continue
                nuevo = "aplicada" if r["estado"] == "autorizado" else "cerrada"
                con.execute("UPDATE pase_azul SET estado=?, decidido=COALESCE(decidido,?), nota=nota||? WHERE id=?",
                            (nuevo, _ahora(), " [ya no está en verde en Magnus]", r["id"]))
                res["aplicadas" if nuevo == "aplicada" else "cerradas"] += 1
        if simular:
            con.rollback()
        else:
            con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return res


# ------------------------------------------------------------------ consultar
def _fila(r, completa=False):
    prop = json.loads(r["propuesta"] or "{}")
    out = {"id": r["id"], "interno": r["interno"], "pedido": r["numero"], "cliente": r["cliente"], "estado": r["estado"], "pase": r["pase"],
           "motivo": prop.get("motivo", ""), "creado": r["creado"], "decidido": r["decidido"], "decidido_por": r["decidido_por"], "nota": r["nota"],
           "entrega": prop.get("entrega"), "equipos": len(prop.get("equipos", [])),
           "naranja": sum(e["naranja"] for e in prop.get("equipos", [])), "amarillo": sum(e["amarillo"] for e in prop.get("equipos", []))}
    if completa:
        out["propuesta"] = prop
    return out


def listar(u, estado=None):
    require(u, "pase_ver")
    con = connect()
    try:
        filas = con.execute("SELECT * FROM pase_azul ORDER BY id DESC LIMIT 300").fetchall()
    finally:
        con.close()
    out = [_fila(r) for r in filas if r["estado"] != "reemplazado"]
    if estado:
        out = [x for x in out if x["estado"] == estado]
    return {"propuestas": out, "plazo_dias": settings.pase_plazo_dias, "escribe_magnus": magnus_api.escritura_habilitada(),
            "fuente": M.fuente_configurada(), "magnus_api": magnus_api.estado()}


def ver(u, pid):
    require(u, "pase_ver")
    con = connect()
    try:
        r = con.execute("SELECT * FROM pase_azul WHERE id=?", (pid,)).fetchone()
    finally:
        con.close()
    if not r:
        raise LookupError("No existe esa propuesta.")
    out = _fila(r, True)
    out["puede_autorizar"] = r["estado"] == "pendiente"
    return out


# ------------------------------------------------------------------ decidir
def autorizar(u, pid, nota=""):
    """Autoriza el pase. Antes vuelve a leer Magnus y las listas: si algo cambió desde la propuesta, NO autoriza."""
    require(u, "pase_autorizar")
    con = connect()
    try:
        r = con.execute("SELECT * FROM pase_azul WHERE id=?", (pid,)).fetchone()
        if not r:
            raise LookupError("No existe esa propuesta.")
        if r["estado"] != "pendiente":
            raise ValueError(f"Esta propuesta ya no se puede autorizar (estado: {r['estado']}).")
        try:
            pedidos, _ = _elegibles()
        except M.PedidosError as e:
            raise ValueError("No se pudo volver a leer Magnus para confirmar, así que no se autoriza: " + str(e))
        p = next((x for x in pedidos if x["interno"] == r["interno"]), None)
        if p is None:
            raise ValueError("El pedido ya no está en verde en Magnus: no hace falta autorizarlo.")
        prop = evaluar_pedido(p, ldm.indice_productos(settings.docs_root))
        if prop["firma"] != r["firma"]:
            raise ValueError("La documentación o el pedido cambiaron desde que se armó la propuesta. Actualizá la lista (se arma una nueva) y revisá de nuevo.")
        con.execute("UPDATE pase_azul SET estado='autorizado', decidido=?, decidido_por=?, nota=? WHERE id=?",
                    (_ahora(), u["email"], (nota or "").strip()[:500], pid))
        escritura = "Pasarlo a azul en Magnus sigue siendo manual."
        if magnus_api.escritura_habilitada():                          # solo después de que una persona autorizó
            try:
                magnus_api.pasar_a_azul(r["interno"])
                escritura = "Se pidió a Magnus el cambio a azul (se confirma cuando el pedido deje de figurar en verde)."
            except magnus_api.NoConfigurado as e:
                escritura = f"No se pudo escribir en Magnus ({e}); hay que pasarlo a mano."
            except Exception as e:                                       # la autorización queda registrada igual
                escritura = f"Falló el pedido a la API de Magnus ({type(e).__name__}); hay que pasarlo a mano."
        services.audit(con, u["email"], "Autorizó pase a azul", f"pase#{pid}",
                       f"Pedido {r['numero'] or r['interno']} · {r['cliente']}. {escritura}" + (f" Nota: {nota.strip()[:200]}" if nota else ""))
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    return ver(u, pid)


def rechazar(u, pid, motivo):
    require(u, "pase_autorizar")
    motivo = (motivo or "").strip()
    if not motivo:
        raise ValueError("Escribí por qué se rechaza el pase.")
    con = connect()
    try:
        r = con.execute("SELECT * FROM pase_azul WHERE id=?", (pid,)).fetchone()
        if not r:
            raise LookupError("No existe esa propuesta.")
        if r["estado"] not in ESTADOS_ABIERTOS:
            raise ValueError(f"Esta propuesta ya no se puede rechazar (estado: {r['estado']}).")
        con.execute("UPDATE pase_azul SET estado='rechazado', decidido=?, decidido_por=?, nota=? WHERE id=?",
                    (_ahora(), u["email"], motivo[:500], pid))
        services.audit(con, u["email"], "Rechazó pase a azul", f"pase#{pid}", f"Pedido {r['numero'] or r['interno']} · {r['cliente']}. Motivo: {motivo[:200]}")
        con.commit()
    finally:
        con.close()
    return ver(u, pid)


# ------------------------------------------------------------------ consulta de estado (solo lectura; la usan el Asistente y el agente Guía)
def estado_de_pedido(valor):
    """Cómo está un pedido de Magnus en el portal: propuesta de pase a azul (con el motivo) y si ya se avisó a Producción.
    No autoriza a nadie: quien la llama ya verificó permisos (persona con «pase_ver» o agente con el scope «estado_leer»)."""
    v = str(valor or "").strip()
    if not v or len(v) > 40:
        raise ValueError("Indicá el número de pedido de Magnus.")
    con = connect()
    try:
        filas = con.execute("SELECT * FROM pase_azul WHERE numero=? OR interno=? ORDER BY id DESC LIMIT 5", (v, int(v) if v.isdigit() and len(v) <= 15 else -1)).fetchall()
        props = []
        for r in filas:
            if r["estado"] == "reemplazado":
                continue
            prop = json.loads(r["propuesta"] or "{}")
            props.append({"pedido": r["numero"], "interno": r["interno"], "cliente": r["cliente"], "estado_en_el_portal": r["estado"], "resultado_de_la_revision": r["pase"],
                          "motivo": prop.get("motivo", ""), "entrega": prop.get("entrega"), "equipos": len(prop.get("equipos", [])),
                          "filas_naranja": sum(e.get("naranja", 0) for e in prop.get("equipos", [])), "filas_amarillo": sum(e.get("amarillo", 0) for e in prop.get("equipos", [])),
                          "decidido_por": r["decidido_por"] or "", "decidido": r["decidido"] or "", "nota": r["nota"] or "", "creado": r["creado"]})
        internos = {p["interno"] for p in props} | ({int(v)} if v.isdigit() and len(v) <= 15 else set())
        envios = []
        for i in sorted(internos):
            e = con.execute("SELECT interno, estado, registrado, lote FROM produccion_envios WHERE interno=?", (i,)).fetchone()
            if e:
                envios.append({"interno": e["interno"], "estado": e["estado"], "registrado": e["registrado"], "lote": e["lote"]})
    finally:
        con.close()
    if not props and not envios:
        return {"encontrado": False, "mensaje": f"El portal no tiene registro del pedido «{v}» en el pase a azul ni en el aviso a Producción. Puede que todavía no se haya evaluado o que el número no sea el de Magnus."}
    return {"encontrado": True, "pase_a_azul": props, "aviso_a_produccion": envios,
            "nota": "«estado_en_el_portal»: pendiente = espera que una persona lo autorice; autorizado/aplicada = ya lo autorizaron; rechazado = una persona lo rechazó. El pase real a azul se hace en Magnus."}
