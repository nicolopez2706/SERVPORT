"""Números e inconsistencias de las carpetas de Z: porcentajes con su base, antigüedad, segundo plano y permisos. Datos inventados."""
import json
import time

import pytest

from test_core import env  # noqa: F401
from test_pase_azul import pz, _ldm, P, BLANCO, NARA  # noqa: F401
from app import zstats as Z
from app.db import connect
from app.permissions import PermissionDenied
from app.router import dispatch
from app.security import make_token


@pytest.fixture()
def zs(pz, monkeypatch):
    Z.vacio_para_pruebas()
    monkeypatch.setenv("Z_RESUMEN_AUTO", "0")
    u, docs, arch, filas = pz
    return u, docs


def test_sin_recorrido_no_inventa_nada(zs):
    u, _ = zs
    r = Z.resumen(u["ing@x"])
    assert r["disponible"] is False and "recorrido" in r["mensaje"].lower() and "Z_RESUMEN_AUTO" in r["mensaje"]
    assert "carpetas" not in r


def test_resumen_con_bases_explicitas(zs):
    u, docs = zs
    d = Z.escanear_ahora()
    assert d["total_carpetas"] == 4 and not d["incompleto"]
    r = Z.resumen(u["ing@x"])
    assert r["disponible"] and r["carpetas"] == 4
    assert r["estados"]["con_lista_leida"] == 3 and r["estados"]["solo_google_sheets"] == 1
    assert r["con_lista_leida"] == 3
    # una sola carpeta con naranja (TMS0K3009AA): 1 de 3 con lista leída = 33,3 %, y 1 de 4 carpetas = 25 %
    assert r["con_naranja"] == {"cantidad": 1, "pct_sobre_con_lista": 33.3, "pct_sobre_total_carpetas": 25.0}
    assert r["con_amarillo"]["cantidad"] == 2                      # BB y TR tienen amarillo
    assert r["solo_blanco"]["cantidad"] == 1
    assert r["sin_lista_o_no_leida"]["cantidad"] == 1
    assert "sobre_con_lista" in r["base_de_los_porcentajes"]
    assert r["filas"]["total"] == 7 and r["filas"]["naranja"] == 1
    assert r["familias_con_mas_naranja"][0]["familia"] == "TR"


def test_filtro_por_familia(zs):
    u, _ = zs
    Z.escanear_ahora()
    r = Z.resumen(u["ing@x"], "bb")
    assert r["carpetas"] == 1 and r["con_naranja"]["cantidad"] == 0 and r["con_amarillo"]["cantidad"] == 1
    r = Z.resumen(u["ing@x"], "NOEXISTE")
    assert r["productos"] == 0 and "No hay carpetas" in r["mensaje"]


def test_inconsistencias_por_tipo(zs):
    u, docs = zs
    (docs / "RD" / P / "SINLISTA01").mkdir(parents=True)              # carpeta sin lista
    Z.escanear_ahora()
    r = Z.inconsistencias(u["ing@x"])
    assert r["cantidad_por_tipo"].get("sin_lista", 0) >= 1 and r["cantidad_por_tipo"].get("solo_google") == 1
    sl = Z.inconsistencias(u["ing@x"], "sin_lista")
    assert [h["producto"] for h in sl["hallazgos"]] == ["SINLISTA01"] and sl["total_filtrado"] == 1
    assert "error" in Z.inconsistencias(u["ing@x"], "inventado") and "tipos válidos" in Z.inconsistencias(u["ing@x"], "inventado")["error"].lower()
    corto = Z.inconsistencias(u["ing@x"], "", "", 1)
    assert len(corto["hallazgos"]) == 1 and corto["recortado"] is True


def test_el_resultado_se_guarda_y_sobrevive_a_un_reinicio(zs):
    u, _ = zs
    Z.escanear_ahora()
    assert (Z._ruta()).exists()
    Z.vacio_para_pruebas()                                           # «reinicio»: la memoria vuelve a cero, el archivo queda
    r = Z.resumen(u["ing@x"])
    assert r["disponible"] and r["carpetas"] == 4 and r["antiguedad_horas"] < 1


def test_resultado_viejo_se_avisa_y_se_pide_uno_nuevo(zs, monkeypatch):
    u, _ = zs
    Z.escanear_ahora()
    d = json.loads(Z._ruta().read_text(encoding="utf-8"))
    d["actualizado"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3 * 86400))
    Z._ruta().write_text(json.dumps(d), encoding="utf-8")
    Z.vacio_para_pruebas()
    llamadas = []
    monkeypatch.setenv("Z_RESUMEN_AUTO", "1")
    monkeypatch.setattr(Z, "_lanzar", lambda: llamadas.append(1) or True)
    r = Z.resumen(u["ing@x"])
    assert r["antiguedad_horas"] > 70 and llamadas == [1]            # contesta con lo que hay, diciendo de cuándo es, y pide uno nuevo
    Z.resumen(u["ing@x"])
    assert llamadas == [1]                                           # y no pide otro en los próximos minutos


def test_permisos(zs):
    u, _ = zs
    with pytest.raises(PermissionDenied):
        Z.resumen({"role": "Administración", "email": "a@x"})
    with pytest.raises(PermissionDenied):
        Z.refrescar(u["ab@x"])                                       # solo Ingeniería, Sistemas o n8n piden un recorrido nuevo
    assert Z.refrescar(u["ing@x"]) is not None


def test_rutas_y_agente(zs):
    from app import agentes
    u, _ = zs
    Z.escanear_ahora()
    con = connect()
    for n in agentes.AGENTES:
        agentes.registrar(con, n)
    con.commit(); con.close()
    st, r = dispatch("GET", "/api/zstats", {"familia": "TR"}, {}, make_token("ing@x"))
    assert st == 200 and r["carpetas"] == 1
    tok = make_token(agentes.correo("analista_z"))
    st, r = dispatch("GET", "/api/agente/z/resumen", {}, {}, tok)
    assert st == 200 and r["con_naranja"]["cantidad"] == 1
    st, r = dispatch("GET", "/api/agente/z/inconsistencias", {"tipo": "solo_google"}, {}, tok)
    assert st == 200 and r["total_filtrado"] == 1
    st, _ = dispatch("GET", "/api/agente/z/resumen", {}, {}, make_token(agentes.correo("corrector_ldm")))
    assert st == 403                                                 # el corrector no tiene el permiso z_leer
    st, _ = dispatch("GET", "/api/zstats", {}, {}, tok)
    assert st == 403                                                 # un token de agente solo sirve en /api/agente/*


# ------------------------------------------------------------------ el Asistente como punto de unión
def test_el_asistente_responde_el_porcentaje_con_su_base(zs):
    from app import assistant
    u, _ = zs
    Z.escanear_ahora()
    r = assistant.responder(u["ing@x"], "¿qué porcentaje de carpetas con lista de productos tiene filas en naranja?")
    assert "1 de las 3 carpetas" in r["text"] and "33.3 %" in r["text"] and "25.0 %" in r["text"]     # copia los números del portal, con base
    assert any("Carpetas revisadas: 4" in b for b in r["bullets"]) and any("TR (1)" in b for b in r["bullets"])
    r = assistant.responder(u["ing@x"], "cuántas carpetas de la familia BB tienen filas amarillas")
    assert "familia BB" in r["text"] and "amarillo" in r["text"] and r["text"].startswith("1 de las 1")


def test_el_asistente_sin_recorrido_lo_dice_y_no_inventa(pz, monkeypatch):
    from app import assistant
    Z.vacio_para_pruebas()
    monkeypatch.setenv("Z_RESUMEN_AUTO", "0")
    u = pz[0]
    r = assistant.responder(u["ing@x"], "qué porcentaje de carpetas tiene naranja")
    assert "todavía no hay un recorrido" in r["text"].lower() and "%" not in r["text"]


def test_el_asistente_lista_inconsistencias(zs):
    from app import assistant
    u, docs = zs
    (docs / "RD" / P / "SINLISTA01").mkdir(parents=True)
    Z.escanear_ahora()
    r = assistant.responder(u["ing@x"], "hay incoherencias en el Z?")
    assert r["text"].startswith("Encontré") and any("SINLISTA01" in b for b in r["bullets"])
    r = assistant.responder(u["ing@x"], "carpetas sin lista")
    assert "de ese tipo" in r["text"]


def test_el_asistente_cuenta_el_estado_de_un_pedido_de_magnus(zs):
    from app import assistant, pase_azul
    u, _ = zs
    pase_azul.evaluar(u["ing@x"])
    r = assistant.responder(u["ab@x"], "¿pasó a azul el pedido 7004?")
    assert r["text"] == "Estado del pedido 7004:" and any("bloquea" in b for b in r["bullets"]) and any("Magnus" in b for b in r["bullets"])
    assert assistant.responder(u["ab@x"], "pedido 12")["text"].startswith("No existe el pedido #12") or "pedido" in assistant.responder(u["ab@x"], "pedido 12")["text"].lower()
    r = assistant.responder(u["ab@x"], "estado en azul del pedido 123456")
    assert "no tiene registro" in r["text"]


def test_los_hallazgos_traen_la_ruta_y_con_tipo_se_listan_por_carpeta(zs):
    """«Decime las rutas de las carpetas con problemas de versión»: una entrada por carpeta, con su ruta completa y todos sus detalles."""
    u, docs = zs
    (docs / "RD" / P / "SINLISTA01").mkdir(parents=True)
    Z.escanear_ahora()
    sl = Z.inconsistencias(u["ing@x"], "sin_lista")["hallazgos"][0]
    assert sl["ruta"].endswith("SINLISTA01") and str(docs) in sl["ruta"]
    r0 = Z._est["datos"]["productos"][0]                                         # un recorrido viejo: sin ruta y con 3 avisos de versión
    viejo = dict(r0, av=["una", "dos", "tres"])
    viejo.pop("ruta", None)
    viejo.pop("carp", None)
    Z._est["datos"]["productos"] = [viejo]
    r = Z.inconsistencias(u["ing@x"], "version", rutas={(viejo["fam"], viejo["prod"]): "Z:\\X\\Y\\carpeta"})
    assert r["total_filtrado"] == 1 and r["cantidad_por_tipo"]["version"] == 3           # 1 carpeta, 3 avisos
    e = r["hallazgos"][0]
    assert e["ruta"] == "Z:\\X\\Y\\carpeta" and e["cantidad"] == 3 and "una" in e["detalle"] and "tres" in e["detalle"]
    assert Z.inconsistencias(u["ing@x"], "version")["hallazgos"][0]["ruta"] == ""        # sin dato, queda vacía: nunca se inventa


def test_se_pueden_listar_las_carpetas_con_filas_naranja_o_amarillas(zs):
    """«¿Qué carpetas tienen filas naranja?»: el resumen cuenta, y este tipo las lista con sus filas y su ruta (sin mezclarse con las inconsistencias)."""
    u, docs = zs
    Z.escanear_ahora()
    n = Z.inconsistencias(u["ing@x"], "fila_naranja")
    assert n["total_filtrado"] == 1 and n["hallazgos"][0]["producto"].startswith("TMS0K3009AA")
    assert "fila(s) naranja" in n["hallazgos"][0]["detalle"] and n["hallazgos"][0]["ruta"].endswith(n["hallazgos"][0]["producto"])
    a = Z.inconsistencias(u["ing@x"], "fila_amarilla")
    assert a["total_filtrado"] == 2                                                     # BB y TR, como cuenta el resumen
    assert "fila_naranja" not in Z.inconsistencias(u["ing@x"])["cantidad_por_tipo"]    # no ensucian el listado general


def test_el_resumen_cuenta_carpetas_y_no_avisos(zs):
    """Una carpeta con dos avisos de versión es UNA carpeta con problema de versión (antes se decían «N carpetas» sumando avisos)."""
    from app import agentes
    u, _ = zs
    Z.escanear_ahora()
    con = connect()
    for n in agentes.AGENTES:
        agentes.registrar(con, n)
    con.commit(); con.close()
    r0 = Z._est["datos"]["productos"][0]
    Z._est["datos"]["productos"] = [dict(r0, av=["hay dos revisiones de la misma versión fuera de OBSOLETO (L1V1R3, L1V1R4): solo puede quedar la última, la anterior debe ir a OBSOLETO",
                                                  "hay dos archivos con la misma versión y revisión L1V2R0 fuera de OBSOLETO: no se sabe cuál es el vigente (¿una copia?)"])]
    tok = make_token(agentes.correo("analista_z"))
    st, r = dispatch("GET", "/api/agente/z/resumen", {}, {}, tok)
    assert st == 200 and r["carpetas_con_cada_hallazgo"]["version"] == 1
    assert r["carpetas_con_aviso_de_version_por_clase"]["revisiones_de_la_misma_version"] == 1
    assert r["carpetas_con_aviso_de_version_por_clase"]["misma_version_y_revision_repetida"] == 1
    st, r = dispatch("GET", "/api/agente/z/inconsistencias", {}, {}, tok)
    assert r["cantidad_por_tipo"]["version"] == 2 and r["carpetas_con_cada_hallazgo"]["version"] == 1 and "CARPETAS" in r["aclaracion"]
