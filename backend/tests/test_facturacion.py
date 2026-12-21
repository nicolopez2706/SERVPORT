"""Facturación: control del mes, punteo, búsqueda, nombres de archivos, permisos y Lexa. Todo con facturas INVENTADAS (crear_facturas_prueba.py) en carpetas temporales."""
import base64
import io
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
pytest.importorskip("pypdfium2")
pytest.importorskip("zxingcpp")

import crear_facturas_prueba as P  # noqa: E402

from app import facturacion as F, facturacion_leer as L, facturacion_lexa as X, progreso  # noqa: E402
from app.db import connect, init_db  # noqa: E402
from app.permissions import PERMS, PermissionDenied  # noqa: E402

HAY_OCR = bool(L.buscar_tesseract())
con_ocr = pytest.mark.skipif(not HAY_OCR, reason="falta Tesseract (el lector de escaneos)")
CUIT = P.EMPRESA["cuit"]


def U(rol):
    return {"email": rol[:3].lower() + "@x", "name": rol, "role": rol}


ADM, ABA, GER, SIS, ING = (U(r) for r in ("Administración", "Abastecimiento", "Gerencia", "Sistemas", "Ingeniería"))


@pytest.fixture(scope="module")
def muestra(tmp_path_factory):
    d = tmp_path_factory.mktemp("facturas_muestra")
    P.crear(d)
    return d


@pytest.fixture
def base(monkeypatch, tmp_path, muestra):
    import shutil
    raiz = tmp_path / "facturas"
    shutil.copytree(muestra, raiz)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FACTURAS_ROOT", str(raiz))
    monkeypatch.setenv("FACT_SEGUNDO_PLANO", "0")
    progreso.vaciar_para_pruebas()
    init_db()
    F.guardar_ajustes(ADM, {"cuit_propio": CUIT})
    return raiz


def adj(nombre, datos):
    return {"name": nombre, "base64": base64.b64encode(datos).decode()}


def controlar(base, u=ADM, listado=None, **mas):
    b = {"periodo": P.PERIODO, "carpetas": [P.CARPETA], "listado": listado or adj("export.xlsx", (base / "export_magnus_prueba.xlsx").read_bytes())}
    return F.ver(u, F.crear_control(u, dict(b, **mas))["id"])


def por_archivo(c):
    return {Path(x["archivo"]).name: x for x in c["items"] if x["archivo"]}


# ------------------------------------------------------------------ control del mes
@con_ocr
def test_control_del_mes_encuentra_lo_que_tiene_que_encontrar(base):
    c = controlar(base)
    assert c["estado"] == "listo" and c["resumen"]["archivos"] == 14
    xs = por_archivo(c)
    for nombre, _f, _arma, _m, esperado in P.casos():
        if nombre:
            assert xs[nombre]["estado"] == esperado, nombre
    assert xs["archivo sin datos.pdf"]["estado"] == "ilegible"
    assert [x["comprobante"] for x in c["items"] if x["estado"] == "sin_archivo"] == ["Factura A 0040-00990001"]
    assert xs["bobinados 2.pdf"]["mal"] == ["iibb"] and "904 Córdoba" in xs["bobinados 2.pdf"]["campos"][-2]["detalle"] + str(xs["bobinados 2.pdf"]["campos"])
    assert xs["chapas fecha.pdf"]["mal"] == ["fecha", "vto"]
    assert xs["flete 1.pdf"]["mal"] == ["codigo"] and xs["flete cf.pdf"]["mal"] == ["codigo"]
    assert xs["luz.pdf"]["mal"] == ["cargas"]
    assert xs["tornilleria 3344.pdf"]["mal"] == ["iva", "total"]
    assert xs["chapas.pdf"]["codigo_sugerido"] == 32
    j = {x["jur"]: x for x in c["resumen"]["jurisdicciones"]}
    assert j[902]["diferencia"] == 1800 and j[904]["diferencia"] == -1800


def test_sin_ocr_los_escaneos_se_avisan_y_lo_demas_anda_igual(base, monkeypatch):
    monkeypatch.setattr(L, "buscar_tesseract", lambda: None)
    c = controlar(base)
    xs = por_archivo(c)
    assert xs["limpieza noviembre.pdf"]["estado"] == "ilegible" and "OCR" in xs["limpieza noviembre.pdf"]["nota"]
    assert xs["FC 15201.pdf"]["estado"] == "ok" and xs["flete 1.pdf"]["mal"] == ["codigo"]
    # al instalar el OCR se vuelve a leer solo lo que había quedado sin leer
    leidos = []
    monkeypatch.setattr(L, "buscar_tesseract", lambda: "tesseract")
    monkeypatch.setattr(L, "leer", lambda d, e, c=None: leidos.append(e) or {"docs": [], "ocr": 1, "sin_ocr": 0})
    F.repetir(ADM, c["id"], {})
    assert 1 <= len(leidos) <= 3


def test_lo_ya_leido_no_se_vuelve_a_leer_y_lo_resuelto_se_conserva(base, monkeypatch):
    c = controlar(base)
    falta = next(x for x in c["items"] if x["estado"] == "falta_cargar")
    F.marcar(ABA, falta["id"], {"hecho": True, "nota": "la cargo hoy"})
    mal = next(x for x in c["items"] if x["comprobante"].endswith("0012-00003344"))
    F.marcar(ABA, mal["id"], {"hecho": True})
    n = []
    real = L.leer
    monkeypatch.setattr(L, "leer", lambda *a, **k: n.append(1) or real(*a, **k))
    # export nuevo con esa factura corregida: deja de figurar como mal cargada
    filas = [dict(m) for _a, _f, _p, m, _e in P.casos() if m]
    for m in filas:
        if m["nro"].endswith("0012-00003344"):
            m.update(iva21=8400, iva105=0, total=48400)
    F.repetir(ADM, c["id"], {"listado": adj("nuevo.xlsx", P.planilla(filas, "Facturas"))})
    d = F.ver(ADM, c["id"])
    assert not n and d["listado"] == "nuevo.xlsx"
    x = next(x for x in d["items"] if x["estado"] == "falta_cargar")
    assert x["revisado_por"] == ABA["email"] and x["nota_persona"] == "la cargo hoy"
    y = next(x for x in d["items"] if x["comprobante"].endswith("0012-00003344"))
    assert y["estado"] == "ok" and not y["revisado_por"]
    assert d["anterior"]["estados"]["mal_cargada"] > d["resumen"]["estados"]["mal_cargada"]
    # reabrir
    F.marcar(ABA, x["id"], {"hecho": False})
    assert not next(z for z in F.ver(ADM, c["id"])["items"] if z["id"] == x["id"])["revisado_por"]


def test_no_escribe_en_la_carpeta_ni_en_los_archivos(base):
    antes = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in base.rglob("*") if p.is_file()}
    c = controlar(base)
    F.exportar(ADM, c["id"])
    F.proponer(ADM, P.CARPETA)
    assert {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in base.rglob("*") if p.is_file()} == antes


def test_export_sin_columnas_utiles_avisa_antes_de_leer_nada(base):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["Color", "Talle"])
    wb.active.append(["rojo", "42"])
    b = io.BytesIO()
    wb.save(b)
    with pytest.raises(ValueError):
        controlar(base, listado=adj("x.xlsx", b.getvalue()))
    with pytest.raises(ValueError):
        controlar(base, listado=adj("x.pdf", b"%PDF-1.4 nada"))
    with pytest.raises(ValueError):
        controlar(base, listado={"name": "x.xlsx", "base64": "@@@"})
    assert F.listar(ADM)["controles"] == []
    assert not F._TRABAJO.locked()


def test_cancelar_deja_el_control_cancelado_y_se_puede_repetir(base, monkeypatch):
    real = L.leer

    def lee(*a, **k):
        for t in progreso.listar()["tareas"]:
            if t["estado"] == "en_curso":
                progreso.pedir_cancelar(ADM, t["id"])
        return real(*a, **k)
    with monkeypatch.context() as m:
        m.setattr(L, "leer", lee)
        c = controlar(base)
    assert c["estado"] == "cancelado" and not F._TRABAJO.locked()
    F.repetir(ADM, c["id"], {})
    assert F.ver(ADM, c["id"])["estado"] == "listo"


def test_reinicio_en_el_medio_se_muestra_como_interrumpido(base):
    c = controlar(base)
    con = connect()
    con.execute("UPDATE fact_controles SET estado='leyendo' WHERE id=?", (c["id"],))
    con.commit()
    con.close()
    progreso.vaciar_para_pruebas()
    assert F.ver(ADM, c["id"])["estado"] == "interrumpido"
    F.repetir(ADM, c["id"], {})
    assert F.ver(ADM, c["id"])["estado"] == "listo"


def test_un_solo_trabajo_a_la_vez(base):
    assert F._TRABAJO.acquire(blocking=False)
    try:
        with pytest.raises(ValueError, match="Ya hay una lectura"):
            controlar(base)
        assert F.listar(ADM)["controles"] == []
    finally:
        F._TRABAJO.release()


def test_segundo_plano_muestra_la_tarea_sin_datos_de_proveedores(base, monkeypatch):
    import time
    monkeypatch.setenv("FACT_SEGUNDO_PLANO", "1")
    c = controlar(base)
    for _ in range(600):
        if F.ver(ADM, c["id"])["estado"] == "listo" and not F._TRABAJO.locked():
            break
        time.sleep(0.05)
    assert F.ver(ADM, c["id"])["estado"] == "listo"
    t = next(t for t in progreso.listar()["tareas"] if t["id"] == f"fact-{c['id']}")
    assert t["estado"] == "listo" and t["vista"] == "fact-control" and t["titulo"] == "Control de facturas · Noviembre 2026"
    txt = json.dumps(progreso.listar(), ensure_ascii=False).lower()
    assert not any(p[1].lower() in txt for p in P.PROV.values()) and "$" not in txt


def test_la_auditoria_no_guarda_datos_de_facturas(base):
    c = controlar(base)
    F.marcar(ADM, c["items"][0]["id"], {"nota": "nota privada"})
    con = connect()
    txt = " ".join(" ".join(map(str, tuple(r))) for r in con.execute("SELECT * FROM audit")).lower()
    con.close()
    assert "control de facturas" in txt and "nota privada" not in txt and not any(p[1].lower() in txt or p[0] in txt for p in P.PROV.values())


def test_excel_del_control(base):
    import openpyxl
    c = controlar(base)
    r = F.exportar(GER, c["id"])
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(r["base64"])))
    assert r["name"] == "control_facturas_2026-11.xlsx"
    assert {"Resumen", "Faltan cargar", "Mal cargadas", "Para revisar", "Sin archivo", "Todas comparadas"} <= set(wb.sheetnames)
    assert wb["Faltan cargar"].max_row == 2 and wb["Faltan cargar"]["F2"].value == 32


def test_excel_no_deja_formulas_de_terceros(base):
    from app import facturacion_excel as E
    assert E._seguro("=HYPERLINK(1)") == "'=HYPERLINK(1)" and E._seguro("-") == "-" and E._seguro(-5) == -5


# ------------------------------------------------------------------ punteo
def test_punteo_solo_mira_las_de_la_lista(base):
    r = F.crear_control(ABA, {"tipo": "punteo", "periodo": P.PERIODO, "carpetas": [P.CARPETA], "listado": adj("punteo.xlsx", (base / "punteo_iva_prueba.xlsx").read_bytes()),
                              "export": adj("export.xlsx", (base / "export_magnus_prueba.xlsx").read_bytes())})
    c = F.ver(ABA, r["id"])
    assert c["tipo"] == "punteo" and not any(x["estado"] in ("falta_cargar", "no_factura") for x in c["items"])
    mal = [x for x in c["items"] if x["estado"] == "mal_cargada"]
    assert [x["mal"] for x in mal] == [["iibb"]]


def test_punteo_avisa_si_la_factura_no_esta_en_magnus_y_busca_en_otras_carpetas(base):
    f = next(f for a, f, *_ in P.casos() if a == "chapas.pdf")
    m = {"cod": 32, "tipo": "FACTURA A", "nro": f"A {f['pv']:04d}-{f['nro']:08d}", "fecha": f["fecha"], "vto": f["vto"], "cuit": f["cuit"], "razon": f["razon"], "neto": f["neto"], "iva21": f["iva"], "iva105": 0, "exento": 0,
         "perc_iva": 0, "iibb": 15000, "jur": "901 - CABA", "total": f["total"]}
    lista = adj("lista.xlsx", P.planilla([m], "Lista"))
    exp = adj("export.xlsx", (base / "export_magnus_prueba.xlsx").read_bytes())
    F.leer_carpeta(ADM, {"carpetas": [P.CARPETA]})
    c = F.ver(ADM, F.crear_control(ADM, {"tipo": "punteo", "periodo": P.PERIODO, "carpetas": ["2026-10 Octubre"], "listado": lista, "export": exp})["id"])
    x = c["items"][0]
    assert len(c["items"]) == 1 and x["mal"] == ["cargas"] and "otra carpeta" in x["nota"] and x["archivo"].endswith("chapas.pdf")
    # sin export: la lista misma dice qué está cargado
    c = F.ver(ADM, F.crear_control(ADM, {"tipo": "punteo", "periodo": P.PERIODO, "carpetas": [P.CARPETA], "listado": lista})["id"])
    assert [x["estado"] for x in c["items"] if x["estado"] != "ilegible"] == ["ok"]


# ------------------------------------------------------------------ carpetas y rutas
@pytest.mark.parametrize("rel,p", [("2026/11 Noviembre", "2026-11"), ("11-2026", "2026-11"), ("NOV 26", "2026-11"), ("202611", "2026-11"), ("2026/11", "2026-11"), ("Facturas 2026/Septiembre", "2026-09"),
                                   ("setiembre 2025", "2025-09"), ("Proveedores", None), ("2026", None), ("Marzo", None), ("2026-11 Noviembre/Servicios", "2026-11")])
def test_periodo_de_una_carpeta(rel, p):
    assert F.periodo_de(rel) == p


@pytest.mark.parametrize("rel", ["../data/portal.db", "a/../../x.pdf", "C:/Windows/x.pdf", "C:\\x.pdf", "a/b:c.pdf", "x\x00.pdf", None, 5])
def test_nunca_sale_de_la_carpeta(base, rel):
    with pytest.raises((ValueError, LookupError)):
        F.archivo(ADM, rel)
    with pytest.raises(ValueError):
        F.crear_control(ADM, {"periodo": P.PERIODO, "carpetas": [rel], "listado": adj("a", b"a")})


def test_solo_abre_facturas_y_no_sigue_vinculos_hacia_afuera(base, tmp_path):
    with pytest.raises(ValueError):
        F.archivo(ADM, "export_magnus_prueba.xlsx")
    r = F.archivo(ADM, f"{P.CARPETA}/chapas.pdf")
    assert r["mime"] == "application/pdf" and base64.b64decode(r["base64"]).startswith(b"%PDF")
    with pytest.raises(LookupError):
        F.archivo(ADM, f"{P.CARPETA}/no existe.pdf")
    (tmp_path / "secreto.pdf").write_bytes(b"%PDF-1.4 secreto")
    try:
        os.symlink(tmp_path / "secreto.pdf", base / "v.pdf")
    except OSError:
        pytest.skip("este sistema no deja crear vínculos")
    with pytest.raises(ValueError):
        F.archivo(ADM, "v.pdf")


def test_sin_configurar_lo_dice(monkeypatch, base):
    monkeypatch.setenv("FACTURAS_ROOT", "")
    assert F.panel(ADM)["raiz_ok"] is False
    with pytest.raises(ValueError, match="FACTURAS_ROOT"):
        F.carpetas(ADM)
    monkeypatch.setenv("FACTURAS_ROOT", str(base / "no"))
    with pytest.raises(ValueError, match="No se encuentra"):
        F.carpetas(ADM)


# ------------------------------------------------------------------ nombres
def test_nombres_se_proponen_se_cambian_y_se_deshacen(base):
    c = controlar(base)
    r = F.proponer(ADM, P.CARPETA)
    por = {x["nombre"]: x for x in r["propuestas"]}
    assert por["FC 15201.pdf"]["nuevo"] == "CABLES DEL CENTRO S.A. - 03-11-2026.pdf" and por["FC 15201.pdf"]["seguro"]
    assert r["bien"] == 1 and all(not x["seguro"] for x in r["propuestas"] if x["nombre"].startswith("limpieza"))
    antes = {p.name: p.read_bytes() for p in (base / P.CARPETA).iterdir()}
    k = F.renombrar(ADM, {"items": [{"rel": x["rel"], "nuevo": x["nuevo"]} for x in r["propuestas"]]})
    assert k["fallos"] == [] and k["cambiados"] == len(r["propuestas"])
    assert (base / P.CARPETA / "CABLES DEL CENTRO S.A. - 03-11-2026.pdf").read_bytes() == antes["FC 15201.pdf"]
    # el control hecho sigue apuntando al archivo, y no hace falta leer de nuevo
    assert any(x["archivo"].endswith("CABLES DEL CENTRO S.A. - 03-11-2026.pdf") for x in F.ver(ADM, c["id"])["items"])
    r2 = F.proponer(ADM, P.CARPETA)
    assert r2["sin_leer"] == 0 and r2["propuestas"] == []
    d = F.deshacer(SIS, k["lote"])
    assert d["fallos"] == [] and {p.name: p.read_bytes() for p in (base / P.CARPETA).iterdir()} == antes
    with pytest.raises(LookupError):
        F.deshacer(SIS, k["lote"])
    assert F.historial_nombres(ADM)["lotes"][0]["deshechos"] == k["cambiados"]


def test_dos_facturas_del_mismo_dia_se_distinguen_por_el_numero(base):
    for i, nro in enumerate((1, 2)):
        (base / "2026-10 Octubre" / f"x{i}.pdf").write_bytes(P.pdf(P.factura("cables", 1, 3, nro, "2026-10-05", 1000)))
    F.leer_carpeta(ADM, {"carpetas": ["2026-10 Octubre"], "para": "nombres"})
    ns = sorted(x["nuevo"] for x in F.proponer(ADM, "2026-10 Octubre")["propuestas"])
    assert ns == ["Cables del Centro S.A. - 05-10-2026 - 0003-00000001.pdf", "Cables del Centro S.A. - 05-10-2026 - 0003-00000002.pdf"]


@pytest.mark.parametrize("nuevo", ["../afuera.pdf", "a/b.pdf", "a\\b.pdf", "CON.pdf", "x.exe", "sin extension", "", "a:b.pdf", "x" * 300 + ".pdf", "chapas fecha.pdf"])
def test_nombres_que_no_se_aceptan(base, nuevo):
    antes = sorted(p.name for p in (base / P.CARPETA).iterdir())
    r = F.renombrar(ADM, {"items": [{"rel": f"{P.CARPETA}/chapas.pdf", "nuevo": nuevo}]})
    assert r["cambiados"] == 0 and len(r["fallos"]) == 1
    assert sorted(p.name for p in (base / P.CARPETA).iterdir()) == antes


def test_si_la_copia_de_respaldo_sale_mal_no_se_cambia_el_nombre(base, monkeypatch):
    escribir = Path.write_bytes
    monkeypatch.setattr(Path, "write_bytes", lambda self, d: escribir(self, d[:-1] if "respaldos" in self.parts else d))
    r = F.renombrar(ADM, {"items": [{"rel": f"{P.CARPETA}/chapas.pdf", "nuevo": "otra.pdf"}]})
    assert r["cambiados"] == 0 and "copia de respaldo" in r["fallos"][0]["motivo"]
    assert (base / P.CARPETA / "chapas.pdf").exists() and not (base / P.CARPETA / "otra.pdf").exists()


def test_cambiar_solo_mayusculas(base):
    r = F.renombrar(ADM, {"items": [{"rel": f"{P.CARPETA}/chapas.pdf", "nuevo": "CHAPAS.pdf"}]})
    assert r["cambiados"] == 1 and "CHAPAS.pdf" in [p.name for p in (base / P.CARPETA).iterdir()]


def test_solo_lectura_no_cambia_nombres(base, monkeypatch):
    monkeypatch.setenv("READ_ONLY", "1")
    with pytest.raises(Exception):
        F.renombrar(ADM, {"items": [{"rel": f"{P.CARPETA}/chapas.pdf", "nuevo": "otra.pdf"}]})
    assert (base / P.CARPETA / "chapas.pdf").exists() and not F._TRABAJO.locked()
    assert controlar(base)["estado"] == "listo"                # controlar no escribe en la red: sigue andando


# ------------------------------------------------------------------ permisos
def test_quien_entra_a_facturacion():
    assert set(PERMS["fact_ver"]) == {"Administración", "Abastecimiento", "Gerencia", "Sistemas"} == set(PERMS["fact_control"])
    assert set(PERMS["fact_renombrar"]) == set(PERMS["fact_config"]) == {"Administración", "Gerencia", "Sistemas"}


@pytest.mark.parametrize("rol", ["Ingeniería", "Colaborador", "Automatización"])
def test_los_demas_no_entran_por_ninguna_ruta(base, monkeypatch, rol):
    from app import router, services
    from app.security import make_token
    u = {"email": "z@x", "name": "Z", "role": rol, "must_change": False}
    monkeypatch.setattr(services, "get_user", lambda e: u)
    tok = make_token("z@x")
    rutas = [(m, p) for m, p, _f in router.ROUTES if p.startswith("/api/facturacion")]
    assert len(rutas) >= 18
    for m, p in rutas:
        st, r = router.dispatch(m, p.replace(r"(\d+)", "1"), {}, {}, tok)
        assert st == 403, (m, p, st, r)


def test_abastecimiento_controla_pero_no_renombra_ni_configura(base):
    assert controlar(base, u=ABA)["estado"] == "listo"
    with pytest.raises(PermissionDenied):
        F.renombrar(ABA, {"items": [{"rel": f"{P.CARPETA}/chapas.pdf", "nuevo": "a.pdf"}]})
    with pytest.raises(PermissionDenied):
        F.guardar_ajustes(ABA, {"codigo_propio": 1})
    with pytest.raises(PermissionDenied):
        F.deshacer(ABA, "x")


def test_ajustes_se_validan(base):
    for b in ({"cuit_propio": "30-70000001-0"}, {"nombres_propios": " "}, {"codigo_propio": "x"}, {"codigo_propio": 36}, {"tolerancia": "-3"}, {"tolerancia": "mil"}, {"formato_fecha": "MM-DD"}):
        with pytest.raises(ValueError):
            F.guardar_ajustes(ADM, b)
    a = F.guardar_ajustes(ADM, {"tolerancia": "2,50", "codigo_propio": "33", "formato_fecha": "AAAA-MM-DD"})["ajustes"]
    assert (a["tolerancia"], a["codigo_propio"], a["cuit_propio"]) == (2.5, 33, CUIT)
    F.leer_carpeta(ADM, {"carpetas": [P.CARPETA]})
    assert any(x["nuevo"].endswith("- 2026-11-03.pdf") for x in F.proponer(ADM, P.CARPETA)["propuestas"])


def test_sugiere_el_cuit_propio(base):
    F.guardar_ajustes(ADM, {"cuit_propio": ""})
    F.leer_carpeta(ADM, {"carpetas": [P.CARPETA]})
    assert F.ver_ajustes(ADM)["cuit_sugerido"] == CUIT


# ------------------------------------------------------------------ buscar y Lexa
def test_buscar(base):
    controlar(base)
    n = lambda t: [x["nro"] for x in F.buscar(ADM, t)["facturas"]]  # noqa: E731
    assert n("0003-00015201") == [15201] and n("15201") == [15201] and n("$ 48.400,00") == [3344]
    assert set(n("cables del centro")) == {15201, 15240, 455} or not HAY_OCR
    assert n("tornilleria") == [3344] and n(L.cuit_lindo(P.PROV["luz"][0])) == [998877, 990001]
    assert n("zzz") == [] and n("") == []


@pytest.mark.parametrize("t", ["¿Qué facturas faltan cargar?", "esta bien cargada la factura 0003-00015201", "buscame las FC de Cables", "hacé el punteo de noviembre", "jurisdicción de IIBB de Chapas", "nota de crédito de Cables",
                               "percepciones de noviembre"])
def test_reconoce_preguntas_de_facturas(t):
    assert X.es_de_facturas(t)


@pytest.mark.parametrize("t", ["dónde está DIS206AA", "cambiar DIS206AA por DIS206BA", "facturación por valor hora de Cronos", "cómo paso un pedido a azul", "mis pedidos", "falta el tornillo M8"])
def test_no_se_mete_en_lo_demas(t):
    assert not X.es_de_facturas(t)


def test_lexa_contesta_con_el_control(base):
    r = X.responder(ADM, "qué facturas faltan cargar?")
    assert "Todavía no se hizo ningún control" in r["text"]
    c = controlar(base)
    r = X.responder(ADM, "qué facturas faltan cargar?")
    assert "Hay 1" in r["text"] and "0008-00045120" in r["bullets"][0] and r["facturas"][0]["archivo"].endswith("chapas.pdf")
    r = X.responder(ADM, "cuáles están mal cargadas en noviembre?")
    assert r["text"].startswith(f"Hay {c['resumen']['estados']['mal_cargada']} mal cargadas")
    assert "0040-00990001" in X.responder(ADM, "cuáles están cargadas pero no en la carpeta?")["bullets"][0]
    assert "904 Córdoba" in " ".join(X.responder(ADM, "iibb por jurisdicción")["bullets"])
    assert "está mal cargada" in X.responder(ADM, "¿está bien cargada la 5-901?")["bullets"][0]
    assert "está bien cargada" in X.responder(ADM, "factura 15201")["bullets"][0]
    assert "Todavía no hay un control terminado de Marzo 2025" in X.responder(ADM, "facturas que faltan cargar de marzo 2025")["text"]
    assert "persona" in X.responder(ADM, "cargá la factura de chapas en magnus")["text"]
    assert len(X.responder(ADM, "facturas mal cargadas de Transporte La Prueba")["bullets"]) == 2
    assert X.responder(ADM, "cómo viene noviembre?")["bullets"][0].startswith("Bien cargadas")
    assert "Control del mes" in [x["label"] for x in X.responder(ADM, "cómo funciona facturación?")["links"]]


def test_las_facturas_nunca_van_a_n8n(base, monkeypatch):
    """Preguntar por facturas en el Asistente general (con los agentes prendidos) lo contesta el portal: no sale ningún pedido de red ni queda en el historial del agente."""
    import urllib.request
    from app import agentes, assistant
    controlar(base)
    monkeypatch.setenv("N8N_AGENTES_URL", "http://127.0.0.1:9/webhook")
    monkeypatch.setenv("N8N_AGENTES_SECRET", "x")

    def no(*a, **k):
        raise AssertionError("salió un pedido a la red")
    monkeypatch.setattr(urllib.request, "build_opener", no)
    r = agentes.consultar(SIS, {"message": "¿qué facturas faltan cargar?", "attachment": {"name": "f.pdf", "mime": "application/pdf", "base64": "QQ=="}})
    assert "0008-00045120" in r["respuesta"] and "no se envió" in r["respuesta"] and r["acciones"][0]["enlace"].startswith("#/fact-control/")
    assert agentes.historial_de(SIS, "general") == []
    assert "0008-00045120" in " ".join(assistant.responder(SIS, "qué facturas faltan cargar")["bullets"])
    r = assistant.responder(ING, "qué facturas faltan cargar")
    assert "bullets" not in r and "Administración" in r["text"]


def test_los_datos_de_facturas_no_estan_en_ninguna_herramienta_de_agentes():
    raiz = Path(__file__).resolve().parent.parent / "app"
    for n in ("agentes.py", "conocimiento.py", "events.py", "derivaciones.py", "magnus_api.py"):
        t = (raiz / n).read_text(encoding="utf-8")
        assert "fact_docs" not in t and "fact_items" not in t and "fact_controles" not in t
    from app import events
    assert not any("factura" in k.lower() for k in events.KINDS)


def test_borrado_de_controles_y_de_lo_leido(base):
    from app import borrado
    c = controlar(base)
    v = borrado.vista(SIS, "facturacion", {"texto": "2026-11"})
    assert v["total"] == 1
    assert borrado.vista(SIS, "facturas_leidas", {})["total"] == 14
    assert borrado.vista(SIS, "facturas_leidas", {"persona": "ana"})["total"] == 0       # no tiene persona: filtrar por persona no borra nada
    con = connect()
    con.execute("DELETE FROM fact_controles WHERE id=?", (c["id"],))
    con.commit()
    assert con.execute("SELECT COUNT(*) FROM fact_items").fetchone()[0] == 0
    con.close()
