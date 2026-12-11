"""Envío a Producción de los pedidos que ya pasaron a azul en Magnus (SOLO LECTURA de Magnus).

Cómo funciona:
  1. n8n (cada tanto) le pide al portal `GET /api/produccion/pendientes`: los pedidos que están en azul en Magnus y todavía no se avisaron.
  2. n8n arma y manda UN mail a Producción con esos pedidos (equipos, cantidades, cliente, entrega, quién autorizó el pase).
  3. Recién si el mail salió, n8n le dice al portal `POST /api/produccion/marcar` y esos pedidos no se vuelven a avisar.
Cuidados:
  * **Línea de base**: la primera vez hay que «inicializar»: los pedidos que ya estaban en azul se anotan como «base» y NO se mandan (si no, se
    mandaría todo el histórico). Mientras no se inicialice, no sale ningún mail.
  * **Modo prueba (por defecto)**: el mail va solo a PRODUCCION_EMAIL_PRUEBA y el portal NO marca nada como enviado. Se pasa a `real` con PRODUCCION_MODO=real.
  * Idempotente: un pedido se marca una sola vez (reintentos de n8n no duplican). Máximo PRODUCCION_MAX_POR_ENVIO pedidos por mail.
  * El nombre del estado «azul» en Magnus (MAGNUS_ESTADOS_AZUL) se confirma mirando los estados que ve el portal (pantalla Producción)."""
import json
import time
from collections import Counter

from . import ldm, magnus_pedidos as M, services
from .config import settings
from .db import connect
from .permissions import require


def _ahora():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _norm_estados(lista):
    return {M._norm(e) for e in lista}


def _leer():
    try:
        pedidos, info = M.leer_pedidos()
    except M.PedidosError as e:
        raise ValueError(str(e))
    return pedidos, info


def _es_azul(p):
    return M._norm(p["estado"]) in _norm_estados(settings.magnus_estados_azul) and M.comprobante_ok(p) and M.fecha_ok(p)


def _equipos(p):
    out, ignorados = [], 0
    for r in p["renglones"]:
        if M.renglon_ignorado(r["codigo"], r.get("linea")):
            ignorados += 1
            continue
        out.append({"codigo": r["codigo"], "descripcion": r.get("descripcion") or "", "cantidad": r.get("cantidad"), "complemento": r.get("complemento") or ""})
    return out, ignorados


def _pase(con, interno):
    """Quién autorizó el pase a azul en el portal (si el pedido pasó por ahí)."""
    r = con.execute("SELECT * FROM pase_azul WHERE interno=? AND estado IN ('autorizado','aplicada') ORDER BY id DESC LIMIT 1", (interno,)).fetchone()
    if not r:
        return None
    prop = json.loads(r["propuesta"] or "{}")
    return {"autorizado_por": r["decidido_por"] or "", "fecha": r["decidido"] or "", "nota": r["nota"] or "",
            "tareas_abastecimiento": [t.get("codigo") for t in prop.get("tareas_abastecimiento", [])][:10]}


def _fila(p, con):
    equipos, ign = _equipos(p)
    return {"interno": p["interno"], "numero": p.get("ped_dev") or "", "cliente": p.get("cliente") or "", "entrega": p.get("entrega"),
            "fecha_pedido": p.get("fecha_pedido"), "observaciones": p.get("observaciones") or "", "comprobante": p.get("comprobante"),
            "equipos": equipos, "renglones_ignorados": ign, "pase": _pase(con, p["interno"]), "url": f"{settings.portal_url}/#/produccion"}


def _destino():
    if settings.produccion_modo == "real":
        return settings.produccion_email_destino
    return [settings.produccion_email_prueba] if settings.produccion_email_prueba else []


def pendientes(u):
    """Pedidos en azul que todavía no se avisaron a Producción. Lo llama n8n; no cambia nada."""
    require(u, "produccion_ver")
    pedidos, info = _leer()
    con = connect()
    try:
        vistos = {r["interno"] for r in con.execute("SELECT interno FROM produccion_envios")}
        hay_base = con.execute("SELECT 1 FROM produccion_envios WHERE estado='base' LIMIT 1").fetchone() is not None
        azules = [p for p in pedidos if _es_azul(p)]
        nuevos = [p for p in azules if p["interno"] not in vistos]
        sin_inicializar = not hay_base and not vistos
        lote = []
        aviso = ""
        if sin_inicializar:
            aviso = "Todavía no se inicializó la línea de base: no se manda ningún mail hasta que una persona lo haga (pantalla Producción)."
        elif not _destino():
            aviso = ("Falta PRODUCCION_EMAIL_DESTINO (modo real)" if settings.produccion_modo == "real" else "Falta PRODUCCION_EMAIL_PRUEBA (modo prueba)") + " en el archivo .env."
        else:
            lote = [_fila(p, con) for p in nuevos[:settings.produccion_max_por_envio]]
        return {"modo": settings.produccion_modo, "para": _destino(), "necesita_inicializar": sin_inicializar, "aviso": aviso,
                "estados_azul": settings.magnus_estados_azul, "azules_en_magnus": len(azules), "pendientes_total": len(nuevos), "pedidos": lote,
                "lote": time.strftime("%Y%m%d-%H%M%S"), "avisos_lectura": info.get("avisos", [])[:5]}
    finally:
        con.close()


def inicializar(u):
    """Línea de base: los pedidos que HOY están en azul se anotan como «base» (no se mandan). Lo hace una persona, una sola vez."""
    require(u, "produccion_admin")
    pedidos, _ = _leer()
    con = connect()
    try:
        if con.execute("SELECT 1 FROM produccion_envios LIMIT 1").fetchone():
            raise ValueError("La línea de base ya está hecha.")
        azules = [p for p in pedidos if _es_azul(p)]
        for p in azules:
            con.execute("INSERT OR IGNORE INTO produccion_envios(interno,numero,cliente,estado,lote,registrado,por,detalle) VALUES(?,?,?,?,?,?,?,?)",
                        (p["interno"], p.get("ped_dev") or "", p.get("cliente") or "", "base", "base", _ahora(), u["email"], "ya estaba en azul al inicializar"))
        services.audit(con, u["email"], "Inicializó el envío a Producción", "", f"{len(azules)} pedidos en azul quedaron como línea de base (no se avisan)")
        con.commit()
        return {"base": len(azules)}
    finally:
        con.close()


def marcar(u, internos, lote=""):
    """n8n avisa que el mail SALIÓ: esos pedidos no se vuelven a mandar. En modo prueba no marca nada."""
    require(u, "produccion_enviar")
    if settings.produccion_modo != "real":
        return {"marcados": 0, "aviso": "Modo prueba: no se marca nada como enviado (para el envío real: PRODUCCION_MODO=real)."}
    if not isinstance(internos, list) or not internos or len(internos) > 200:
        raise ValueError("Hay que indicar la lista de pedidos enviados (1 a 200).")
    try:
        ids = [int(x) for x in internos]
    except (TypeError, ValueError):
        raise ValueError("Los números de pedido tienen que ser enteros.")
    pedidos, _ = _leer()
    por = {p["interno"]: p for p in pedidos}
    con = connect()
    try:
        n = 0
        for i in ids:
            p = por.get(i)
            if not p or not _es_azul(p):
                continue                                  # solo se marcan pedidos que realmente están en azul
            cur = con.execute("INSERT OR IGNORE INTO produccion_envios(interno,numero,cliente,estado,lote,registrado,por,detalle) VALUES(?,?,?,?,?,?,?,?)",
                              (i, p.get("ped_dev") or "", p.get("cliente") or "", "enviado", str(lote)[:40], _ahora(), u["email"], ""))
            n += cur.rowcount
        if n:
            services.audit(con, u["email"], "Avisó pedidos en azul a Producción", "", f"{n} pedidos · lote {str(lote)[:40]}")
        con.commit()
        return {"marcados": n, "ya_marcados": len(ids) - n}
    finally:
        con.close()


def reenviar(u, interno):
    """Una persona pide que un pedido ya avisado se vuelva a mandar en el próximo envío (borra su marca)."""
    require(u, "produccion_admin")
    con = connect()
    try:
        r = con.execute("SELECT * FROM produccion_envios WHERE interno=?", (int(interno),)).fetchone()
        if not r:
            raise LookupError("Ese pedido no figura en los envíos.")
        con.execute("DELETE FROM produccion_envios WHERE interno=?", (int(interno),))
        services.audit(con, u["email"], "Pidió reenviar un pedido a Producción", f"interno {interno}", f"estaba {r['estado']} (lote {r['lote']})")
        con.commit()
        return {"ok": True}
    finally:
        con.close()


def estado(u):
    """Para la pantalla: configuración, estados que ve el portal en Magnus, pendientes e historial."""
    require(u, "produccion_ver")
    out = {"modo": settings.produccion_modo, "para": _destino(), "estados_azul": settings.magnus_estados_azul, "max_por_envio": settings.produccion_max_por_envio,
           "error": "", "estados_vistos": {}, "azules_en_magnus": 0, "pendientes": [], "pendientes_total": 0}
    con = connect()
    try:
        out["envios"] = [dict(r) for r in con.execute("SELECT * FROM produccion_envios ORDER BY registrado DESC, interno DESC LIMIT 60")]
        out["base"] = con.execute("SELECT COUNT(*) FROM produccion_envios WHERE estado='base'").fetchone()[0]
        out["enviados"] = con.execute("SELECT COUNT(*) FROM produccion_envios WHERE estado='enviado'").fetchone()[0]
        out["inicializado"] = bool(con.execute("SELECT 1 FROM produccion_envios LIMIT 1").fetchone())
        try:
            pedidos, _ = _leer()
        except ValueError as e:
            out["error"] = str(e)
            return out
        out["estados_vistos"] = dict(Counter((p["estado"] or "(vacío)") for p in pedidos if M.comprobante_ok(p)).most_common(12))
        vistos = {r["interno"] for r in con.execute("SELECT interno FROM produccion_envios")}
        azules = [p for p in pedidos if _es_azul(p)]
        nuevos = [p for p in azules if p["interno"] not in vistos]
        out["azules_en_magnus"] = len(azules)
        out["pendientes_total"] = len(nuevos)
        out["pendientes"] = [{"interno": p["interno"], "numero": p.get("ped_dev") or "", "cliente": p.get("cliente") or "", "entrega": p.get("entrega")} for p in nuevos[:30]]
        return out
    finally:
        con.close()
