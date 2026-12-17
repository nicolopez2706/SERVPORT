"""Herramientas de los agentes de n8n: identidad y permisos por agente, solo lectura, validación de propuestas. Datos inventados."""
import json
import time

import openpyxl
import pytest
from openpyxl import Workbook

from test_core import env  # noqa: F401
from test_pase_azul import P, _ldm, BLANCO, AMAR
from app import agentes as A, magnus_api
from app.db import connect
from app.permissions import PermissionDenied


@pytest.fixture()
def ag(env, tmp_path, monkeypatch):
    services, u, docs, data = env
    con = connect()
    for n in A.AGENTES:
        A.registrar(con, n)
    con.commit(); con.close()
    for n in A.AGENTES:
        u[n] = services.get_user(A.correo(n))
    wb = Workbook(); ws = wb.active
    ws.append(["Código", "Descripción"])
    for c, d in [("GABRCI4HMA", "Gabinete RC inteligente 110-50"), ("TRT11050AC", "Trafo principal RCT 110-50"), ("TRT11050AD", "Trafo principal RCT 110-50 rev D"),
                 ("DIS206AA", "Disipador")]:
        ws.append([c, d])
    exp = tmp_path / "articulos.xlsx"; wb.save(exp)
    monkeypatch.setenv("MAGNUS_EXPORT", str(exp))
    p = docs / "RC" / P / "RIT4H2MA 110 50 CD L" / "02 - Listado de Materiales" / "RIT4H2MA_L1V1R0_x.xlsx"
    p.parent.mkdir(parents=True)
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Listado de Materiales"
    ws.append(["Item", "Referencia", "Detalle", "Código Magnus", "Fabricante", "Proveedor", "Cantidad"])
    ws.append([1, "G1", "Gabinete RC inteligente 110-50", "GABRCI4HMA", "-", "-", 1])        # ok
    ws.append([2, "T1", "Trafo principal RCT 110-50", "TRT11050AB", "S", "S", 1])             # no existe (hay AC y AD parecidos)
    ws.append([3, "D1", "Disipador", "", "-", "-", 2])                                        # sin código
    ws.append([4, "X1", "Otra cosa totalmente distinta", "DIS206AA", "-", "-", 2])            # descripción distinta
    wb.save(p)
    return u, docs


def test_identidad_y_permisos_por_agente(ag):
    u, _ = ag
    assert A.codigo_leer(u["escaner_doc"], "RIT4H2MA")["familia"] == "RC"
    with pytest.raises(PermissionDenied):                                # el escáner no tiene permiso de leer Magnus
        A.magnus_buscar(u["escaner_doc"], codigo="GABRCI4HMA")
    with pytest.raises(PermissionDenied):                                # nadie tiene herramienta de datos sin ser agente
        A.codigo_leer(u["ing@x"], "RIT4H2MA")
    with pytest.raises(PermissionDenied):
        A.codigo_familias(u["corrector_ldm"])                            # el corrector no lee instructivos
    assert A.magnus_buscar(u["corrector_ldm"], codigo="GABRCI4HMA")["existe"] is True


def test_apagar_un_agente_lo_corta_al_instante(ag):
    u, _ = ag
    A.codigo_leer(u["codificador"], "RIT4H2MA")
    con = connect(); con.execute("UPDATE agentes SET activo=0 WHERE nombre='codificador'"); con.commit(); con.close()
    with pytest.raises(PermissionDenied):
        A.codigo_leer(u["codificador"], "RIT4H2MA")


def test_limite_por_minuto(ag, monkeypatch):
    u, _ = ag
    monkeypatch.setattr(A, "MAX_POR_MINUTO", 3)
    A._ventanas.clear()
    for _ in range(3):
        A.codigo_leer(u["codificador"], "RIT4H2MA")
    with pytest.raises(ValueError, match="Demasiadas"):
        A.codigo_leer(u["codificador"], "RIT4H2MA")


def test_comparar_lista_contra_magnus(ag):
    u, _ = ag
    r = A.comparar_lista(u["corrector_ldm"], "RIT4H2MA")
    assert r["ok"] == 1 and len(r["sin_codigo"]) == 1
    ne = r["no_existe_en_magnus"][0]
    assert ne["codigo"] == "TRT11050AB" and {s["codigo"] for s in ne["sugerencias"]} >= {"TRT11050AC", "TRT11050AD"}
    assert r["descripcion_distinta"][0]["codigo"] == "DIS206AA"


def test_propuesta_corregir_se_valida_con_reglas_fijas(ag):
    u, _ = ag
    c = u["corrector_ldm"]
    base = {"codigo_producto": "RIT4H2MA", "cambios": [{"fila": 3, "codigo_actual": "TRT11050AB", "codigo_nuevo": "TRT11050AC", "motivo": "rev. vigente"}]}
    with pytest.raises(ValueError, match="no existe en Magnus"):                       # el modelo inventó un código
        A.crear_propuesta(c, "corregir_ldm", {**base, "cambios": [{**base["cambios"][0], "codigo_nuevo": "TRT99999ZZ"}]}, "clave-invento-1")
    with pytest.raises(ValueError, match="código actual"):                             # la fila no tiene ese código
        A.crear_propuesta(c, "corregir_ldm", {**base, "cambios": [{**base["cambios"][0], "codigo_actual": "OTRO"}]}, "clave-otro-0001")
    with pytest.raises(ValueError, match="no existe en la lista"):
        A.crear_propuesta(c, "corregir_ldm", {**base, "cambios": [{**base["cambios"][0], "fila": 99}]}, "clave-fila-0001")
    p = A.crear_propuesta(c, "corregir_ldm", base, "clave-buena-0001")
    assert p["estado"] == "pendiente" and p["datos"]["cambios"][0]["descripcion_magnus"].startswith("Trafo principal")
    assert A.crear_propuesta(c, "corregir_ldm", base, "clave-buena-0001")["repetida"] is True      # reintento de n8n: no duplica
    with pytest.raises(PermissionDenied):
        A.crear_propuesta(u["escaner_doc"], "corregir_ldm", base, "clave-escaner-1")                 # sin permiso de proponer


def test_alta_magnus_validaciones_y_aprobacion_humana(ag):
    u, _ = ag
    cg = u["cargador_magnus"]
    with pytest.raises(ValueError, match="ya existe en Magnus"):
        A.crear_propuesta(cg, "alta_magnus", {"codigo": "DIS206AA", "descripcion": "x", "fuera_de_instructivo": True}, "clave-alta-0001")
    with pytest.raises(ValueError, match="instructivo"):
        A.crear_propuesta(cg, "alta_magnus", {"codigo": "RIT9", "descripcion": "x"}, "clave-alta-0002")
    p = A.crear_propuesta(cg, "alta_magnus", {"codigo": "RIT4H2MB", "descripcion": "Cargador RC", "fuentes": ["plano.pdf"]}, "clave-alta-0003")
    with pytest.raises(ValueError, match="pendiente"):
        A.crear_propuesta(cg, "alta_magnus", {"codigo": "RIT4H2MB", "descripcion": "Cargador RC"}, "clave-alta-0004")
    with pytest.raises(PermissionDenied):
        A.decidir_propuesta(u["corrector_ldm"], p["id"], True)                  # un agente nunca aprueba
    with pytest.raises(PermissionDenied):
        A.decidir_propuesta(u["ab@x"], p["id"], True)
    r = A.decidir_propuesta(u["ing@x"], p["id"], True, "ok")
    assert r["estado"] == "aprobada" and "a mano" in r["resultado"] and r["decidido_por"] == "ing@x"      # API de Magnus apagada
    with pytest.raises(ValueError, match="ya está"):
        A.decidir_propuesta(u["ing@x"], p["id"], False)
    assert not magnus_api.escritura_habilitada()


def test_codigo_armar_lo_compone_el_portal(ag):
    u, _ = ag
    r = A.codigo_armar(u["codificador"], "RC", {"modelo": "RIT", "tension": "4", "corriente": "H", "cadenas": "2", "version": "M"})
    assert r["ok"] and r["valido"] and r["codigo"].startswith("RIT4H2M")
    assert A.codigo_armar(u["codificador"], "RC", {"modelo": "RIT"})["ok"] is False                      # faltan datos: no inventa


def test_doc_escanear_encuentra_problemas(ag):
    u, docs = ag
    (docs / "RC" / P / "RIT9Z9ZZ 1 2").mkdir(parents=True)                      # sin lista y con código raro
    (docs / "RC" / P / "RIT4H2MA copia").mkdir()                                  # mismo código que el existente
    r = A.doc_escanear(u["escaner_doc"], "RC")
    tipos = {(h["tipo"], h["producto"]) for h in r["hallazgos"]}
    assert ("sin_lista", "RIT9Z9ZZ 1 2") in tipos and any(t == "duplicado" for t, _ in tipos)


def test_puente_al_orquestador(ag, monkeypatch):
    import http.server, threading
    visto = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            visto["token"] = self.headers.get("X-Portal-Token")
            visto["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps({"respuesta": "Listo.", "acciones": [], "pendientes": [], "agentes_usados": ["codificador"]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    u, _ = ag
    with pytest.raises(ValueError, match="N8N_AGENTES_URL"):
        A.consultar(u["ing@x"], {"message": "hola"})
    monkeypatch.setenv("N8N_AGENTES_URL", f"http://127.0.0.1:{srv.server_port}/webhook/servport-agentes")
    monkeypatch.setenv("N8N_AGENTES_SECRET", "secreto-de-prueba")
    r = A.consultar(u["ing@x"], {"message": "¿qué es RIT4H2MA?", "session": "a b/c"})
    assert r["respuesta"] == "Listo." and visto["token"] == "secreto-de-prueba"
    assert visto["body"]["usuario"]["email"] == "ing@x" and visto["body"]["sesion"] == "abc"
    with pytest.raises(ValueError, match="PDF"):
        A.consultar(u["ing@x"], {"message": "x", "attachment": {"mime": "application/x-msdownload", "base64": "AA=="}})
    with pytest.raises(ValueError, match="2000"):
        A.consultar(u["ing@x"], {"message": "x" * 2001})
    srv.shutdown()


# ---------------------------------------------------------------- regla «se usa siempre la última revisión»
def test_ultima_revision_de_un_codigo():
    from app import codificacion
    existentes = {"RIT4H2MA": "a", "RIT4H2MB": "b", "RIT4H2MD": "d", "RIT3F1MA": "x"}
    r = codificacion.revisiones_existentes("RIT4H2MA", existentes)
    assert r["ultima"] == "D" and r["codigo_ultimo"] == "RIT4H2MD" and [x[0] for x in r["revisiones"]] == ["A", "B", "D"]
    assert codificacion.revisiones_existentes("RIT3F1MA", existentes)["ultima"] == "A"
    assert codificacion.revisiones_existentes("ZZZ999", existentes) is None            # sin familia con revisión: no se opina


def test_el_corrector_ve_la_ultima_revision(ag, tmp_path, monkeypatch):
    u, docs = ag
    wb = Workbook(); ws = wb.active
    ws.append(["Código", "Descripción"])
    for c, d in [("RIT4H2MA", "Cargador RC 110-50"), ("RIT4H2MB", "Cargador RC 110-50 rev B"), ("RIT3F1MA", "Cargador RC 48-30")]:
        ws.append([c, d])
    exp = tmp_path / "art2.xlsx"; wb.save(exp)
    monkeypatch.setenv("MAGNUS_EXPORT", str(exp))
    p = docs / "RC" / P / "KIT1 prueba" / "KIT1_L1V1R0_x.xlsx"
    p.parent.mkdir(parents=True)
    w = openpyxl.Workbook(); s = w.active; s.title = "Listado de Materiales"
    s.append(["Item", "Referencia", "Detalle", "Código Magnus", "Fabricante", "Proveedor", "Cantidad"])
    s.append([1, "A", "Cargador RC 110-50", "RIT4H2MA", "-", "-", 1])          # existe, pero hay una B más nueva
    s.append([2, "B", "Cargador RC 110-50", "RIT4H2MC", "-", "-", 1])          # no existe: la última existente es la B
    s.append([3, "C", "Cargador RC 48-30", "RIT3F1MA", "-", "-", 1])           # ya es la última
    w.save(p)
    r = A.comparar_lista(u["corrector_ldm"], "KIT1")
    assert [x["codigo_ultimo"] for x in r["revision_mas_nueva_en_magnus"]] == ["RIT4H2MB"]
    sug = r["no_existe_en_magnus"][0]["sugerencias"]
    assert sug[0]["codigo"] == "RIT4H2MB" and "última revisión" in sug[0]["motivo"]
    prop = A.crear_propuesta(u["corrector_ldm"], "corregir_ldm", {"codigo_producto": "KIT1", "cambios": [
        {"fila": 2, "codigo_actual": "RIT4H2MA", "codigo_nuevo": "RIT4H2MB", "motivo": "última revisión"}]}, "clave-prueba-001")
    assert prop["estado"] == "pendiente"


def test_versiones_de_la_lista_y_avisos(ag):
    from app import ldm
    u, docs = ag
    base = docs / "RC" / P / "VER1 prueba" / "02 - Listado de Materiales"
    for n in ("VER1_L1V1R3_24-04-2025.xlsx", "VER1_L1V1R4_01-05-2025.xlsx", "VER1_L1V2R0_01-02-2025.xlsx", "VER1_sin_version.xlsx"):
        _ldm(base / n, [None])
    (base / "OBSOLETO").mkdir()
    _ldm(base / "OBSOLETO" / "VER1_L1V0R1_x.xlsx", [None])                  # dentro de OBSOLETO no se mira
    (base / "VER1_L1V3R0_x.gsheet - Acceso directo.lnk").write_bytes(b"x")
    versiones, avisos = ldm.versiones_producto(base.parent)
    assert {v["version"] for v in versiones} == {"L1V1R3", "L1V1R4", "L1V2R0", "", "L1V3R0"}
    assert next(v for v in versiones if v["vigente"])["version"] == "L1V3R0"           # la última: mayor versión
    # Regla de Nico: conviven versiones (V1, V2, V3), pero no dos revisiones de la misma versión (R3 y R4 de V1). El nombre sin versión y la copia local vieja no son error.
    assert len(avisos) == 1 and "dos revisiones de la misma versión" in avisos[0] and "L1V1R3" in avisos[0] and "L1V1R4" in avisos[0]
    p = A.producto(u["escaner_doc"], "VER1")
    assert p["avisos_de_versiones"] and any(v["vigente"] for v in p["versiones_de_la_lista"])
    hall = A.doc_escanear(u["escaner_doc"], "RC")["hallazgos"]
    assert any(h["tipo"] == "version_de_lista" and h["producto"].startswith("VER1") for h in hall)


def test_campos_del_alta_sin_definir_no_inventa(ag):
    u, _ = ag
    c = A.campos_alta(u["cargador_magnus"])
    assert c["estado"] == "sin_definir" and c["campos"] == [] and c["completo"] is False
    with pytest.raises(PermissionDenied):
        A.campos_alta(u["escaner_doc"])                                         # el escáner no lee Magnus
    prop = A.crear_propuesta(u["cargador_magnus"], "alta_magnus", {"codigo": "RIT4H2MB", "descripcion": "Cargador RC 110-50 rev B", "campos": {"unidad": "UN"}}, "clave-alta-0001")
    assert prop["datos"]["campos_pendientes"] is True and prop["datos"]["campos"] == {"unidad": "UN"}


def test_campos_del_alta_definidos_se_exigen(ag, monkeypatch):
    u, _ = ag
    monkeypatch.setattr(A, "_campos_alta", lambda: {"estado": "definido", "completo": True, "convencion_descripcion": "",
                                                   "campos": [{"clave": "unidad", "nombre": "Unidad de medida", "obligatorio": True, "opciones": ["UN", "KG"]}]})
    with pytest.raises(ValueError, match="Unidad de medida"):
        A.crear_propuesta(u["cargador_magnus"], "alta_magnus", {"codigo": "RIT4H2MB", "descripcion": "x"}, "clave-alta-0002")
    with pytest.raises(ValueError, match="no válido"):
        A.crear_propuesta(u["cargador_magnus"], "alta_magnus", {"codigo": "RIT4H2MB", "descripcion": "x", "campos": {"unidad": "XX"}}, "clave-alta-0003")
    ok = A.crear_propuesta(u["cargador_magnus"], "alta_magnus", {"codigo": "RIT4H2MB", "descripcion": "x", "campos": {"unidad": "UN"}}, "clave-alta-0004")
    assert ok["datos"]["campos_pendientes"] is False


def test_doc_escanear_no_se_cuelga_si_las_carpetas_tardan(ag, monkeypatch):
    """Recorrer carpetas por la red puede tardar minutos y n8n corta a los 60 s: se contesta a tiempo con lo que haya y el escaneo sigue
    en segundo plano; al volver a pedirlo, ya está completo."""
    import threading
    u, docs = ag
    (docs / "RC" / P / "RIT9Z9ZZ 1 2").mkdir(parents=True)
    (docs / "RC" / P / "RIT4H2MA copia").mkdir()
    A._ESCANEOS.clear()
    soltar = threading.Event()
    real = A.ldm._recorrer
    monkeypatch.setattr(A.ldm, "_recorrer", lambda c: (soltar.wait(10), real(c))[1])       # la red «se pone lenta»
    monkeypatch.setattr(A, "ESCANEO_PRESUPUESTO_SEG", 0.8)
    r = A.doc_escanear(u["escaner_doc"], "RC")
    assert r["recortado"] is True and r["en_curso"] is True and r["carpetas_recorridas"] == 0 and "nota" in r
    assert "duplicado" in {h["tipo"] for h in r["hallazgos"]} and "sin_lista" not in {h["tipo"] for h in r["hallazgos"]}   # lo barato ya está
    soltar.set()
    monkeypatch.setattr(A, "ESCANEO_PRESUPUESTO_SEG", 10)
    r2 = A.doc_escanear(u["escaner_doc"], "RC")                                              # mismo escaneo, ahora terminado
    assert r2["recortado"] is False and "nota" not in r2 and r2["carpetas_recorridas"] == r2["productos_revisados"]
    assert ("sin_lista", "RIT9Z9ZZ 1 2") in {(h["tipo"], h["producto"]) for h in r2["hallazgos"]}
    A._ESCANEOS.clear()


def _borrar_indice():
    A._cache.update(idx=None, root=None, t=0, armando=False, indice_error=None)


def test_el_indice_de_productos_se_guarda_en_disco_y_se_reusa(ag):
    u, docs = ag
    _borrar_indice()
    idx = A._indice()
    assert A._indice_archivo().exists() and idx
    _borrar_indice()                                                          # «se reinició el portal»: sin tocar la red, se lee de disco
    original = A.ldm.indice_productos
    A.ldm.indice_productos = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debía recorrer la red"))
    try:
        assert set(A._indice()) == set(idx)
    finally:
        A.ldm.indice_productos = original


def test_sin_indice_y_con_red_lenta_el_pedido_no_espera_de_mas(ag, monkeypatch):
    import threading
    u, docs = ag
    _borrar_indice()
    A._indice_archivo().unlink(missing_ok=True)
    soltar = threading.Event()
    real = A.ldm.indice_productos
    monkeypatch.setattr(A.ldm, "indice_productos", lambda *a, **k: (soltar.wait(10), real(*a, **k))[1])
    monkeypatch.setattr(A, "INDICE_ESPERA_SEG", 0.5)
    t0 = time.monotonic()
    with pytest.raises(ValueError) as e:
        A._indice()
    assert time.monotonic() - t0 < 3 and "Estoy armando" in str(e.value) and "permisos" in str(e.value)
    soltar.set()
    monkeypatch.setattr(A, "INDICE_ESPERA_SEG", 10)
    assert A._indice()                                                        # el armado siguió en segundo plano y ahora está listo


def test_un_indice_viejo_se_usa_al_instante_y_se_refresca_aparte(ag, monkeypatch):
    u, docs = ag
    _borrar_indice()
    viejo = A._indice()
    A._cache["t"] = time.time() - 99999
    llamadas = []
    real = A.ldm.indice_productos
    monkeypatch.setattr(A.ldm, "indice_productos", lambda *a, **k: (llamadas.append(1), real(*a, **k))[1])
    assert A._indice() is viejo                                               # devuelve lo que hay sin esperar
    for _ in range(50):
        if llamadas and not A._cache.get("armando"):
            break
        time.sleep(0.1)
    assert llamadas and time.time() - A._cache["t"] < 60


def test_precalentar_arma_el_indice_sin_hacer_esperar(ag):
    u, docs = ag
    _borrar_indice()
    A._indice_archivo().unlink(missing_ok=True)
    t0 = time.monotonic()
    A.precalentar()                                                           # vuelve enseguida: el armado sigue en segundo plano
    assert time.monotonic() - t0 < 2
    for _ in range(100):
        if A._cache["idx"] is not None:
            break
        time.sleep(0.1)
    assert A._cache["idx"] and A._indice_archivo().exists()
