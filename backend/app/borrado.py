"""Borrado de datos del portal: pedidos de prueba, auditoría, solicitudes, avisos, consultas derivadas y la memoria de Lexa.

Reglas:
  - Solo el área Sistemas (permiso «borrado»).
  - SIEMPRE con el PIN propio de cada persona y su clave de SERVPORT: se piden en cada borrado, no queda nada habilitado. El PIN se guarda cifrado (scrypt) y,
    tras 5 intentos equivocados, se bloquea 15 minutos.
  - Primero se ve qué se borraría (vista previa, sin PIN); al borrar se vuelve a calcular y tiene que dar la misma cantidad.
  - Cada borrado deja una constancia (quién, cuándo, qué, cuántos y con qué filtros; nunca el contenido) en `borrado_registro`,
    que ninguna pantalla ni ruta del portal puede borrar.
Los archivos de las planillas nunca se tocan: solo se borran datos del portal (y, en los pedidos, su carpeta de respaldos)."""
import datetime as dt
import json
import os
import re
import shutil

from . import services
from .config import settings
from .db import connect
from .security import check_password, hash_password

PIN_FALLOS_MAX = 5
BLOQUEO_MIN = 15
MUESTRA = 40
_PIN = re.compile(r"^\d{6,10}$")
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ------------------------------------------------------------------ categorías
# Cada categoría simple: tabla, columna clave, columnas de fecha / persona / estado y las de texto para buscar.
SIMPLES = {
    "auditoria": {"label": "Auditoría del portal", "tabla": "audit", "pk": "id", "fecha": "at", "persona": "by", "estado": None,
                  "texto": ["action", "target", "detail"], "resumen": lambda r: f"{r['at']} · {r['by']} · {r['action']} {r['target'] or ''} {r['detail'] or ''}",
                  "desc": "Las anotaciones de quién hizo qué en pedidos, usuarios, limpieza, etc."},
    "auditoria_cronos": {"label": "Auditoría de Cronos", "tabla": "cr_auditoria", "pk": "id", "fecha": "en", "persona": "por", "estado": None,
                         "texto": ["accion", "entidad", "motivo"], "resumen": lambda r: f"{r['en']} · {r['por']} · {r['accion']} {r['entidad']} {r['motivo'] or ''}",
                         "desc": "Los cambios de tiempos, tareas y proyectos de Cronos."},
    "solicitudes": {"label": "Solicitudes y avisos de códigos que faltan", "tabla": "requests", "pk": "id", "fecha": "at", "persona": "by", "estado": "status",
                    "texto": ["what", "kind", "code", "note"], "resumen": lambda r: f"{r['at']} · {r['by']} · {r['status']} · {r['what']}",
                    "desc": "Los avisos de «falta este código» y su resolución."},
    "avisos_produccion": {"label": "Avisos a Producción (registro de envíos)", "tabla": "produccion_envios", "pk": "interno", "fecha": "registrado", "persona": "por",
                          "estado": "estado", "texto": ["numero", "cliente", "detalle", "lote"],
                          "resumen": lambda r: f"{r['registrado']} · {r['por']} · {r['estado']} · pedido {r['numero']} {r['cliente']}",
                          "desc": "Qué pedidos ya se avisaron a Producción. Si se borra uno, el portal lo vuelve a considerar «sin enviar»."},
    "derivaciones": {"label": "Consultas derivadas a una persona", "tabla": "derivaciones", "pk": "id", "fecha": "creado", "persona": "de_email", "estado": "estado",
                     "texto": ["mensaje", "area", "contexto", "nota"], "resumen": lambda r: f"{r['creado']} · {r['de_email']} · {r['estado']} · {r['mensaje']}",
                     "desc": "Lo que el Asistente no resolvió y se derivó por Slack o mail."},
    "tiempos_cronos": {"label": "Tiempos de Cronos (cronómetros y horas cargadas)", "tabla": "cr_registros", "pk": "id", "fecha": "inicio", "persona": "email", "estado": None,
                       "texto": ["nota", "origen"],
                       "resumen": lambda r: f"{r['inicio']} → {r['fin'] or 'cronómetro corriendo'} · {r['email']} · tarea #{r['tarea_id']}" + (f" · {r['nota']}" if r["nota"] else ""),
                       "desc": "Los registros de tiempo de las tareas de Cronos (los que se cargan con el cronómetro o a mano). Las tareas, proyectos y grupos NO se borran."},
    "facturacion": {"label": "Controles y punteos de Facturación", "tabla": "fact_controles", "pk": "id", "fecha": "creado", "persona": "creado_por", "estado": "estado",
                    "texto": ["periodo", "tipo", "listado"], "resumen": lambda r: f"{r['creado']} · {r['creado_por']} · {r['tipo']} {r['periodo']} · {r['listado']}",
                    "desc": "Los resultados de los controles de facturas (con lo que se marcó como resuelto). Los archivos de las facturas y Magnus NO se tocan."},
    "facturas_leidas": {"label": "Facturas leídas (memoria de lectura)", "tabla": "fact_docs", "pk": "rel", "fecha": "leido", "persona": "''", "estado": None,
                        "texto": ["rel"], "resumen": lambda r: f"{r['leido']} · {r['rel']}",
                        "desc": "Lo que el portal guardó al leer cada factura. Si se borra, la próxima vez las vuelve a leer. Los archivos NO se tocan."},
    "lexa_memoria": {"label": "Memoria de Lexa", "tabla": "lexa_memoria", "pk": "id", "fecha": "creado", "persona": "email", "estado": None,
                     "texto": ["texto"], "resumen": lambda r: f"{r['creado']} · {r['email']} · {r['texto']}",
                     "desc": "Lo que Lexa recuerda de cada persona."},
}

CATEGORIAS = {"pedidos": {"label": "Pedidos (con su historial y su carpeta de respaldos)",
                          "desc": "Pedidos de cambio de código y de reemplazos. Los archivos de las planillas ya modificados NO se tocan."}}
CATEGORIAS.update({k: {"label": v["label"], "desc": v["desc"]} for k, v in SIMPLES.items()})
FILTROS = ["ids", "desde", "hasta", "persona", "estado", "texto"]
PREFIJOS = ("", "mantener_")            # lo que se borra y lo que se MANTIENE (se borra todo lo que coincide con lo primero, salvo lo que coincide con lo segundo)


# ------------------------------------------------------------------ PIN
def _ahora():
    return dt.datetime.now()


def _registrar(con, by, accion, categoria="", cantidad=0, filtros=None, detalle=""):
    con.execute("INSERT INTO borrado_registro(at,by,accion,categoria,cantidad,filtros,detalle) VALUES(?,?,?,?,?,?,?)",
                (services.now(), by, accion, categoria, cantidad, json.dumps(filtros or {}, ensure_ascii=False), detalle))


def _bloqueo(fila):
    """Minutos que faltan para que se desbloquee (0 si no está bloqueado)."""
    if not fila or not fila["bloqueado_hasta"]:
        return 0
    falta = (dt.datetime.fromisoformat(fila["bloqueado_hasta"]) - _ahora()).total_seconds()
    return max(0, int(falta // 60) + 1) if falta > 0 else 0


def _fallo(con, email):
    """Cuenta un intento equivocado; al llegar al máximo bloquea. Siempre deja constancia. Devuelve el mensaje para la persona."""
    f = con.execute("SELECT fallos FROM borrado_pin WHERE email=?", (email,)).fetchone()
    n = (f["fallos"] if f else 0) + 1
    if n >= PIN_FALLOS_MAX:
        hasta = (_ahora() + dt.timedelta(minutes=BLOQUEO_MIN)).isoformat(timespec="seconds")
        con.execute("UPDATE borrado_pin SET fallos=0, bloqueado_hasta=? WHERE email=?", (hasta, email))
        _registrar(con, email, "PIN incorrecto: bloqueado", detalle=f"{PIN_FALLOS_MAX} intentos seguidos; bloqueado {BLOQUEO_MIN} minutos")
        con.commit()
        return f"PIN incorrecto. Se bloqueó el borrado por {BLOQUEO_MIN} minutos."
    con.execute("UPDATE borrado_pin SET fallos=? WHERE email=?", (n, email))
    _registrar(con, email, "PIN incorrecto", detalle=f"intento {n} de {PIN_FALLOS_MAX}")
    con.commit()
    return f"PIN incorrecto. Te quedan {PIN_FALLOS_MAX - n} intentos antes de que se bloquee."


def _verificar_pin(con, email, pin):
    fila = con.execute("SELECT * FROM borrado_pin WHERE email=?", (email,)).fetchone()
    if not fila:
        raise ValueError("Todavía no creaste tu PIN de borrado. Crealo primero (arriba, en «Tu PIN»).")
    m = _bloqueo(fila)
    if m:
        raise services.PermissionDenied(f"El borrado está bloqueado por intentos equivocados. Probá de nuevo en {m} minutos.")
    if not pin or not check_password(str(pin), fila["pin_hash"]):
        raise services.PermissionDenied(_fallo(con, email))
    con.execute("UPDATE borrado_pin SET fallos=0, bloqueado_hasta=NULL WHERE email=?", (email,))


def estado(user):
    """Qué ve la pantalla: si ya tiene PIN, si está bloqueado, y las categorías con sus filtros."""
    services.require(user, "borrado")
    con = connect()
    try:
        f = con.execute("SELECT * FROM borrado_pin WHERE email=?", (user["email"],)).fetchone()
        return {"pin": {"tiene": bool(f), "bloqueado_min": _bloqueo(f), "cambiado": (f["cambiado"] or f["creado"]) if f else None},
                "categorias": [{"key": k, **v} for k, v in CATEGORIAS.items()], "filtros": FILTROS,
                "max_fallos": PIN_FALLOS_MAX, "bloqueo_min": BLOQUEO_MIN}
    finally:
        con.close()


def poner_pin(user, pin, password="", pin_actual=""):
    """Crea o cambia el PIN propio (6 a 10 números). Para crearlo se pide la clave de ingreso; para cambiarlo, el PIN actual o la clave
    (si se olvidó), para que nadie lo cambie desde una sesión abierta ajena."""
    services.require(user, "borrado")
    pin = str(pin or "").strip()
    if not _PIN.match(pin):
        raise ValueError("El PIN tiene que ser de 6 a 10 números, sin letras ni espacios.")
    con = connect()
    try:
        fila = con.execute("SELECT * FROM borrado_pin WHERE email=?", (user["email"],)).fetchone()
        m = _bloqueo(fila)
        if m:
            raise services.PermissionDenied(f"Hay intentos equivocados: probá de nuevo en {m} minutos.")
        u = con.execute("SELECT pw_hash FROM users WHERE email=? AND active=1", (user["email"],)).fetchone()
        ok_clave = bool(password) and bool(u) and check_password(password, u["pw_hash"])
        ok_pin = bool(fila) and bool(pin_actual) and check_password(str(pin_actual), fila["pin_hash"])
        if not (ok_clave or ok_pin):
            if fila:
                raise services.PermissionDenied(_fallo(con, user["email"]).replace("PIN incorrecto", "El PIN actual o la clave no son correctos"))
            raise ValueError("Para crear el PIN escribí tu clave de ingreso (la correcta).")
        if fila and ok_pin and check_password(pin, fila["pin_hash"]):
            raise ValueError("El PIN nuevo tiene que ser distinto del actual.")
        h = hash_password(pin)
        if fila:
            con.execute("UPDATE borrado_pin SET pin_hash=?, cambiado=?, fallos=0, bloqueado_hasta=NULL WHERE email=?", (h, services.now(), user["email"]))
        else:
            con.execute("INSERT INTO borrado_pin(email,pin_hash,creado) VALUES(?,?,?)", (user["email"], h, services.now()))
        _registrar(con, user["email"], "PIN cambiado" if fila else "PIN creado", detalle="con el PIN actual" if (fila and ok_pin) else "con la clave de ingreso")
        con.commit()
        return {"ok": True, "cambiado": bool(fila)}
    finally:
        con.close()


# ------------------------------------------------------------------ qué se borraría
def _limpiar_filtros(f):
    f = f or {}
    out = {}
    for pre in PREFIJOS:
        ids = f.get(pre + "ids")
        if ids not in (None, "", []):
            if isinstance(ids, str):
                ids = [x for x in re.split(r"[\s,;]+", ids.strip()) if x]
            try:
                out[pre + "ids"] = sorted({int(str(x).lstrip("#")) for x in ids})
            except (TypeError, ValueError):
                raise ValueError("Los números (ids) tienen que ser enteros separados por coma: por ejemplo 12, 13, 15.")
        for k in ("desde", "hasta"):
            v = (f.get(pre + k) or "").strip()
            if v:
                if not _FECHA.match(v):
                    raise ValueError(f"La fecha «{k}» tiene que ser AAAA-MM-DD (por ejemplo 2026-12-18).")
                out[pre + k] = v
        if out.get(pre + "desde") and out.get(pre + "hasta") and out[pre + "desde"] > out[pre + "hasta"]:
            raise ValueError("La fecha «desde» no puede ser posterior a «hasta».")
        for k in ("persona", "estado", "texto"):
            v = (f.get(pre + k) or "").strip()
            if v:
                out[pre + k] = v[:200]
    if f.get("con_auditoria") in (True, 1, "1", "true", "on", "si", "sí"):
        out["con_auditoria"] = True
    return out


def _condiciones(spec, f, pre, params):
    c = []
    if f.get(pre + "ids"):
        c.append(f"{spec['pk']} IN ({','.join('?' * len(f[pre + 'ids']))})")
        params += f[pre + "ids"]
    if f.get(pre + "desde"):
        c.append(f"substr({spec['fecha']},1,10) >= ?"); params.append(f[pre + "desde"])
    if f.get(pre + "hasta"):
        c.append(f"substr({spec['fecha']},1,10) <= ?"); params.append(f[pre + "hasta"])
    if f.get(pre + "persona"):
        c.append(f"{spec['persona']} LIKE ?"); params.append(f"%{f[pre + 'persona']}%")
    if f.get(pre + "estado") and spec["estado"]:
        c.append(f"{spec['estado']} = ?"); params.append(f[pre + "estado"])
    if f.get(pre + "texto"):
        c.append("(" + " OR ".join(f"{col} LIKE ?" for col in spec["texto"]) + ")"); params += [f"%{f[pre + 'texto']}%"] * len(spec["texto"])
    return c


def _donde(spec, f, params):
    """Condiciones SQL (con parámetros): se borra lo que cumple los filtros de borrar y NO cumple los de mantener.
    Las columnas salen de la tabla de arriba, nunca de lo que escribe la persona."""
    c = _condiciones(spec, f, "", params)
    k = _condiciones(spec, f, "mantener_", params)
    if k:
        c.append("NOT (" + " AND ".join(k) + ")")
    return (" WHERE " + " AND ".join(c)) if c else ""


PEDIDOS = {"pk": "id", "fecha": "created_at", "persona": "created_by", "estado": "status", "texto": ["type", "params", "result"]}


def _titulo_pedido(r):
    p = json.loads(r["params"])
    return f"Pedido #{r['id']} · {r['type']} · {r['status']} · " + (f"{p.get('from')} → {p.get('to')}" if r["type"] == "codigo" else f"reemplazos de {p.get('code')}")


def _tam_carpeta(ruta):
    n = 0
    for base, _, files in os.walk(ruta):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return n


def _buscar(con, categoria, f):
    """(filas completas, advertencias, bytes) de lo que coincide con los filtros."""
    if categoria == "pedidos":
        params = []
        rows = con.execute("SELECT * FROM orders" + _donde(PEDIDOS, f, params) + " ORDER BY id", params).fetchall()
        avis, ejec = [], [r for r in rows if r["status"] == "ejecutando"]
        rows = [r for r in rows if r["status"] != "ejecutando"]
        if ejec:
            avis.append(f"{len(ejec)} pedido(s) se están aplicando ahora (#{', #'.join(str(r['id']) for r in ejec)}): esos no se borran.")
        aplicados = [r for r in rows if r["status"] in ("completado", "parcial")]
        if aplicados:
            avis.append(f"{len(aplicados)} pedido(s) tienen cambios aplicados en las planillas: se borra el pedido y sus respaldos, así que YA NO SE PODRÁN REVERTIR "
                        "(las planillas quedan como están).")
        bytes_ = sum(_tam_carpeta(settings.backup_dir / f"pedido_{r['id']}") for r in rows)
        return rows, avis, bytes_
    spec = SIMPLES[categoria]
    params = []
    rows = con.execute(f"SELECT * FROM {spec['tabla']}" + _donde(spec, f, params) + f" ORDER BY {spec['pk']}", params).fetchall()  # nosec B608
    avis = []
    if categoria == "tiempos_cronos":
        corr = [r for r in rows if not r["fin"] and not r["eliminado"]]
        if corr:
            avis.append(f"{len(corr)} cronómetro(s) están corriendo ahora: se borran igual y esas personas pierden el que tenían en marcha.")
        marcados = [r for r in rows if r["eliminado"]]
        if marcados:
            avis.append(f"{len(marcados)} registro(s) ya estaban dados de baja en Cronos: se borran del todo.")
    if categoria == "avisos_produccion" and rows:
        avis.append("Esos pedidos van a figurar otra vez como «sin enviar a Producción».")
    return rows, avis, 0


def _lista(f):
    return ", ".join(str(x) for x in f["ids"][:12]) + ("…" if len(f["ids"]) > 12 else "")


def vista(user, categoria, filtros):
    """Qué se borraría con estos filtros (no borra nada ni pide PIN)."""
    services.require(user, "borrado")
    if categoria not in CATEGORIAS:
        raise ValueError("Elegí qué querés borrar.")
    f = _limpiar_filtros(filtros)
    con = connect()
    try:
        rows, avis, bytes_ = _buscar(con, categoria, f)
        extra = 0
        if categoria == "pedidos" and f.get("con_auditoria") and rows:
            extra = _auditoria_de(con, [r["id"] for r in rows], contar=True)
            avis.append(f"Además se borran {extra} anotaciones de la auditoría que hablan de esos pedidos.")
        if not rows and f.get("estado"):
            avis.append(f"Ningún registro tiene el estado «{f['estado']}». El estado tiene que ser exacto (por ejemplo cancelado, falló, revertido); si querés cualquiera, dejalo vacío.")
        if not any(k for k in f if not k.startswith("mantener_") and k != "con_auditoria"):
            avis.append("No pusiste filtros de lo que se borra: se borra TODO lo de esta categoría" + (", menos lo que marcaste para mantener." if any(k.startswith("mantener_") for k in f) else "."))
        elif any(k.startswith("mantener_") for k in f):
            avis.append("Se mantiene lo que coincide con tus filtros de «Mantener».")
        if categoria == "pedidos":
            muestra = [{"id": r["id"], "texto": _titulo_pedido(r), "fecha": r["created_at"]} for r in rows[:MUESTRA]]
        else:
            spec = SIMPLES[categoria]
            muestra = [{"id": r[spec["pk"]], "texto": spec["resumen"](r)[:220], "fecha": r[spec["fecha"]]} for r in rows[:MUESTRA]]
        return {"categoria": categoria, "filtros": f, "total": len(rows), "muestra": muestra, "advertencias": avis, "bytes": bytes_, "auditoria_extra": extra}
    finally:
        con.close()


def _auditoria_de(con, ids, contar=False):
    n = 0
    for i in range(0, len(ids), 400):
        trozo = [f"#{x}" for x in ids[i:i + 400]]
        marcas = ",".join("?" * len(trozo))
        if contar:
            n += con.execute(f"SELECT COUNT(*) FROM audit WHERE target IN ({marcas})", trozo).fetchone()[0]  # nosec B608
        else:
            n += con.execute(f"DELETE FROM audit WHERE target IN ({marcas})", trozo).rowcount  # nosec B608
    return n


def borrar(user, categoria, filtros, pin, esperado, password):
    """Borra de verdad. Pide el PIN y la clave de ingreso al SERVPORT de quien lo hace, y que la cantidad coincida con la vista previa."""
    services.require(user, "borrado")
    if categoria not in CATEGORIAS:
        raise ValueError("Elegí qué querés borrar.")
    if not password:
        raise ValueError("Para confirmar, escribí tu clave de SERVPORT.")
    f = _limpiar_filtros(filtros)
    con = connect()
    try:
        _verificar_pin(con, user["email"], pin)                    # un PIN equivocado cuenta el intento y deja constancia
        u = con.execute("SELECT pw_hash FROM users WHERE email=? AND active=1", (user["email"],)).fetchone()
        if not u or not check_password(str(password), u["pw_hash"]):   # una clave equivocada cuenta como un intento más
            raise services.PermissionDenied(_fallo(con, user["email"]).replace("PIN incorrecto", "Tu clave de SERVPORT no es correcta"))
        rows, _, _ = _buscar(con, categoria, f)
        if esperado is None or int(esperado) != len(rows):
            con.commit()
            raise ValueError(f"Lo que se borraría cambió (en la vista previa eran {esperado}, ahora son {len(rows)}). Volvé a mirar la vista previa.")
        if not rows:
            con.commit()
            raise ValueError("No hay nada para borrar con esos filtros.")
        pk = "id" if categoria == "pedidos" else SIMPLES[categoria]["pk"]
        ids = [r[pk] for r in rows]
        tabla = "orders" if categoria == "pedidos" else SIMPLES[categoria]["tabla"]
        con.execute("BEGIN IMMEDIATE") if not con.in_transaction else None
        for i in range(0, len(ids), 400):
            trozo = ids[i:i + 400]
            marcas = ",".join("?" * len(trozo))
            if categoria == "pedidos":
                con.execute(f"DELETE FROM events WHERE order_id IN ({marcas})", trozo)  # nosec B608
            con.execute(f"DELETE FROM {tabla} WHERE {pk} IN ({marcas})", trozo)  # nosec B608
        extra = _auditoria_de(con, ids) if (categoria == "pedidos" and f.get("con_auditoria")) else 0
        detalle = (f"ids: {_lista({'ids': ids})}" if ids else "") + (f"; auditoría de esos pedidos: {extra}" if extra else "")
        _registrar(con, user["email"], "Borró", categoria, len(ids) + 0, f, detalle)
        con.commit()
        fallos = []
        if categoria == "pedidos":                                 # los respaldos del pedido (después de confirmar en la base)
            for oid in ids:
                carpeta = settings.backup_dir / f"pedido_{oid}"
                if carpeta.exists():
                    try:
                        shutil.rmtree(carpeta)
                    except OSError as e:
                        fallos.append(f"No se pudo borrar la carpeta de respaldos del pedido #{oid}: {e}")
            if fallos:
                c2 = connect()
                try:
                    _registrar(c2, user["email"], "Borró (con avisos)", categoria, len(ids), f, " | ".join(fallos)[:900])
                    c2.commit()
                finally:
                    c2.close()
        return {"ok": True, "borrados": len(ids), "auditoria_extra": extra, "categoria": categoria, "avisos": fallos}
    finally:
        con.close()


def registro(user, limite=300):
    services.require(user, "borrado")
    con = connect()
    try:
        return [dict(r) for r in con.execute("SELECT at,by,accion,categoria,cantidad,filtros,detalle FROM borrado_registro ORDER BY id DESC LIMIT ?", (int(limite),))]
    finally:
        con.close()
