"""Herramientas de los agentes de n8n: identidad y permisos por agente, solo lectura, validación de propuestas. Datos inventados."""
import json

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
