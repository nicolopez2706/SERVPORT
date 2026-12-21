"""Revisiones y obsoletos: duplicados, casos para decidir, carpetas obsoletas (más de 10 años), selección de lo que se ejecuta,
papelera y deshacer. Cada prueba arma sus carpetas en un lugar temporal."""
import datetime as dt
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from openpyxl import Workbook

from app import engine, limpieza
from app.limpieza import nombre_base

AHORA = dt.datetime(2026, 12, 17, 12, 0, 0)
T0 = time.time() - 40 * 86400          # una fecha reciente cualquiera


def hacer(path, filas=None, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Items"
    ws.append(["Codigo", "Descripcion", "Cantidad"])
    for r in filas or [["AA1", "uno", 1]]:
        ws.append(r)
    wb.save(path)
    fecha(path, mtime)
    return path


def fecha(path, mtime):
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def a_xls(xlsx, destino, mtime=None):
    """Copia de un .xlsx guardada como .xls con LibreOffice (en pruebas que lo necesitan)."""
    if not engine.find_soffice():
        pytest.skip("falta LibreOffice")
    tmp = destino.parent / "_conv"
    tmp.mkdir(parents=True, exist_ok=True)
    subprocess.run([engine.find_soffice(), "--headless", "--convert-to", "xls", "--outdir", str(tmp), str(xlsx)], check=True, capture_output=True, timeout=180)
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp / (Path(xlsx).stem + ".xls")), destino)
    shutil.rmtree(tmp, ignore_errors=True)
    fecha(destino, mtime)
    return destino


@pytest.fixture()
def docs(tmp_path, monkeypatch):
    d = tmp_path / "docs"
    d.mkdir()
    monkeypatch.setenv("DOCS_ROOT", str(d))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXTRA_ROOTS", "")
    from app import db
    db.init_db()
    limpieza.invalidar()
    return d


def an(docs, **k):
    return limpieza.analizar(docs, forzar=True, ahora=AHORA, **k)


def nombres(lst, campo="file"):
    return sorted(x[campo].replace("\\", "/").split("/")[-1] for x in lst)


# ------------------------------------------------------------------ nombres
@pytest.mark.parametrize("a,b", [
    ("Lista.xlsx", "Lista - copia.xlsx"), ("Lista.xlsx", "Lista - Copia.xls"), ("Lista.xlsx", "Lista (1).xlsx"), ("Lista.xlsx", "Lista (12).ods"),
    ("Lista.xlsx", "Copia de Lista.xlsx"), ("Lista.xlsx", "Lista - copia (2).xlsx"), ("Lista.xlsx", "LISTA.xls"), ("Lista.xlsx", "Lista_copia.xlsx"),
])
def test_nombres_que_son_copias(a, b):
    assert nombre_base(a) == nombre_base(b)


@pytest.mark.parametrize("a,b", [("Lista.xlsx", "Lista2.xlsx"), ("Lista.xlsx", "Lista final.xlsx"), ("Lista R1.xlsx", "Lista R2.xlsx")])
def test_nombres_que_no_son_copias(a, b):
    assert nombre_base(a) != nombre_base(b)


# ------------------------------------------------------------------ duplicados idénticos: queda el último en modificarse
def test_copia_identica_el_mas_antiguo_va_a_obsoleto(docs):
    p = docs / "RIT" / "02"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 3600)
    r = an(docs)
    assert [(a["tipo"], a["file"].split("/")[-1], a["keep"]) for a in r["acciones"]] == [("duplicado", "Lista.xlsx", "Lista - copia.xlsx")]
    assert r["conflictos"] == []


def test_queda_el_ultimo_modificado_sin_importar_el_nombre(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0 + 3600)             # el original es el más nuevo
    hacer(p / "Lista (1).xlsx", mtime=T0)
    r = an(docs)
    assert [(a["file"].split("/")[-1], a["keep"]) for a in r["acciones"]] == [("Lista (1).xlsx", "Lista.xlsx")]


@pytest.mark.parametrize("nuevo_es_xls", [True, False])
def test_xls_y_xlsx_iguales_queda_el_mas_nuevo(docs, nuevo_es_xls):
    p = docs / "RIT"
    base = hacer(p / "_base.xlsx", [["AA1", "uno", 1.0], ["AA2", "dos", 2]])
    a_xls(base, p / "Lista.xls", mtime=T0 + (3600 if nuevo_es_xls else 0))
    shutil.copy(base, p / "Lista.xlsx")
    fecha(p / "Lista.xlsx", T0 if nuevo_es_xls else T0 + 3600)
    base.unlink()
    r = an(docs)
    assert r["conflictos"] == [], r["omitidos"]
    viejo, nuevo = ("Lista.xlsx", "Lista.xls") if nuevo_es_xls else ("Lista.xls", "Lista.xlsx")
    assert [(a["file"].split("/")[-1], a["keep"]) for a in r["acciones"]] == [(viejo, nuevo)]


def test_misma_fecha_exacta_lo_decide_una_persona(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0)
    r = an(docs)
    assert r["acciones"] == []
    assert len(r["conflictos"]) == 1 and r["conflictos"][0]["motivos"] == ["misma_fecha"]
    assert nombres(r["conflictos"][0]["archivos"], "nombre") == ["Lista - copia.xlsx", "Lista.xlsx"]


def test_contenido_distinto_lo_decide_una_persona_aunque_las_fechas_difieran(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", [["AA1", "uno", 1]], mtime=T0)
    hacer(p / "Lista (1).xlsx", [["AA1", "uno", 2]], mtime=T0 + 99999)
    r = an(docs)
    assert r["acciones"] == [] and len(r["conflictos"]) == 1 and r["conflictos"][0]["motivos"] == ["distintos"]
    f = r["conflictos"][0]["archivos"][0]
    assert f["ruta"].endswith(".xlsx") and os.path.isabs(f["ruta"])       # la ruta completa, para poder abrirlo


def test_tres_copias_dos_iguales_y_una_distinta(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", [["AA1", "uno", 1]], mtime=T0)
    hacer(p / "Lista - copia.xlsx", [["AA1", "uno", 1]], mtime=T0 + 100)
    hacer(p / "Lista (2).xlsx", [["ZZ", "otro", 9]], mtime=T0 + 200)
    r = an(docs)
    assert [a["file"].split("/")[-1] for a in r["acciones"]] == ["Lista.xlsx"]         # la copia idéntica más vieja sale sola
    assert nombres(r["conflictos"][0]["archivos"], "nombre") == ["Lista (2).xlsx", "Lista - copia.xlsx"]


def test_numeros_iguales_aunque_se_guarden_distinto(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", [["AA1", "uno", 5]], mtime=T0)
    hacer(p / "Lista - copia.xlsx", [["AA1", "uno", 5.0]], mtime=T0 + 5)
    assert len(an(docs)["acciones"]) == 1


def test_no_se_mueve_nada_si_no_se_puede_leer_el_contenido(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    (p / "Lista - copia.xlsx").write_bytes(b"esto no es una planilla")
    fecha(p / "Lista - copia.xlsx", T0 + 50)
    r = an(docs)
    assert r["acciones"] == [] and r["conflictos"] == []
    assert any("no se pudo leer" in o["motivo"] for o in r["omitidos"])


def test_archivos_que_no_son_planillas_no_se_revisan_ni_se_comparan(docs):
    """La regla es solo para planillas: PDF, planos, fotos y copias de seguridad (Altium ~(1), «- copia») se dejan como están."""
    p = docs / "RIT"
    for nom, datos, t in (("Plano.pdf", b"AAA", T0), ("Plano (1).pdf", b"AAA", T0 + 10), ("Plano.dwg", b"AAA", T0 + 20), ("Otro.pdf", b"BBB", T0),
                          ("Otro - copia.pdf", b"CCC", T0 + 5), ("foto.jpeg", b"1", T0), ("foto (1).jpeg", b"2", T0), ("PdA.~(1).PcbDoc", b"x", T0), ("PdA.~(2).PcbDoc", b"y", T0)):
        (p / nom).parent.mkdir(parents=True, exist_ok=True)
        (p / nom).write_bytes(datos)
        fecha(p / nom, t)
    r = an(docs)
    assert r["acciones"] == [] and r["conflictos"] == [] and r["omitidos"] == []


def test_accesos_directos_iguales_o_distintos(docs):
    from app import links
    p = docs / "EH"
    p.mkdir()
    for nom, destino, t in (("lista - Acceso directo.lnk", r"G:\Unidades\Doc\a.gsheet", T0), ("lista - Acceso directo (1).lnk", r"G:\Unidades\Doc\a.gsheet", T0 + 9),
                            ("otra.lnk", r"G:\Unidades\Doc\b.gsheet", T0), ("otra - copia.lnk", r"G:\Unidades\Doc\c.gsheet", T0 + 9)):
        (p / nom).write_bytes(links.build_lnk(destino))
        fecha(p / nom, t)
    r = an(docs)
    assert [a["file"].split("/")[-1] for a in r["acciones"]] == ["lista - Acceso directo.lnk"]
    assert nombres(r["conflictos"][0]["archivos"], "nombre") == ["otra - copia.lnk", "otra.lnk"]


def test_archivo_abierto_por_otra_persona_no_se_toca(docs, monkeypatch):
    monkeypatch.setattr(engine, "_tomado_ahora", lambda p: True)          # Excel lo tiene abierto de verdad (en Windows una marca sola ya no alcanza)
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    (p / "~$Lista.xlsx").write_bytes(b"x")
    r = an(docs)
    assert r["acciones"] == [] and any("abierto" in o["motivo"] for o in r["omitidos"])


# ------------------------------------------------------------------ revisiones
def test_revision_anterior_va_a_obsoleto_y_las_versiones_conviven(docs):
    p = docs / "MODULOS" / "MDA300"
    for n in ("MDA300_L1V1R0_10-10-24.xlsx", "MDA300_L1V1R1_10-10-24.xlsx", "MDA300_L1V1R2_10-10-24.xlsx", "MDA300_L1V2R0_10-10-24.xlsx"):
        hacer(p / n, [["AA1", n, 1]], mtime=T0)
    r = an(docs)
    assert nombres(r["acciones"]) == ["MDA300_L1V1R0_10-10-24.xlsx", "MDA300_L1V1R1_10-10-24.xlsx"]
    assert {a["tipo"] for a in r["acciones"]} == {"revision"} and r["con_varias_versiones"] == 1


def test_misma_revision_con_nombres_distintos_no_se_adivina(docs):
    p = docs / "MODULOS" / "MDA300"
    hacer(p / "MDA300_L1V1R1_10-10-24.xlsx", [["AA1", "a", 1]], mtime=T0)
    hacer(p / "MDA300_L1V1R1_12-10-24.xlsx", [["AA1", "b", 1]], mtime=T0 + 5)
    r = an(docs)
    assert r["acciones"] == [] and r["conflictos"][0]["motivos"] == ["misma_revision"]


# ------------------------------------------------------------------ carpetas obsoletas: solo la antigüedad
def test_en_carpetas_obsoletas_no_se_limpia_nada_que_se_repita(docs):
    for nombre in ("OBSOLETO", "Obsoletos", "RIT4 - codificacion OBSOLETA"):
        o = docs / "RIT" / nombre
        hacer(o / "Lista_L1V1R0_01-01-26.xlsx", mtime=T0)
        hacer(o / "Lista_L1V1R1_01-01-26.xlsx", mtime=T0)
        hacer(o / "Lista - copia.xlsx", mtime=T0)
        hacer(o / "Lista.xlsx", mtime=T0)
    r = an(docs)
    assert r["acciones"] == [] and r["conflictos"] == [] and r["vencidos"] == []


def test_solo_los_de_mas_de_10_anios_van_a_la_papelera(docs):
    o = docs / "RIT" / "OBSOLETO"
    limite = limpieza._fecha_limite(AHORA)
    def ts(d):
        return d.timestamp()
    hacer(o / "justo.xlsx", mtime=ts(limite))                                            # exactamente 10 años: NO
    hacer(o / "casi.xlsx", mtime=ts(limite + dt.timedelta(days=1)))                      # 10 años menos un día: NO
    hacer(o / "vencido.xlsx", mtime=ts(limite - dt.timedelta(seconds=1)))                # un segundo más de 10 años: SÍ
    hacer(o / "muy_viejo.xlsx", mtime=ts(dt.datetime(2005, 5, 5)))
    hacer(o / "reciente.xlsx", mtime=T0)
    hacer(o / "sin_fecha.xlsx", mtime=0)                                                 # fecha de 1970: no es confiable
    hacer(o / "futuro.xlsx", mtime=ts(AHORA + dt.timedelta(days=30)))
    r = an(docs)
    assert nombres(r["vencidos"]) == ["muy_viejo.xlsx", "vencido.xlsx"]
    assert nombres(r["fechas_dudosas"]) == ["sin_fecha.xlsx"] or "sin_fecha.xlsx" in nombres(r["fechas_dudosas"])
    assert "futuro.xlsx" not in nombres(r["vencidos"]) and "justo.xlsx" not in nombres(r["vencidos"])


def test_los_de_mas_de_10_anios_dentro_de_una_subcarpeta_de_obsoletos_tambien(docs):
    hacer(docs / "RIT" / "OBSOLETO" / "viejos" / "x.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    assert nombres(an(docs)["vencidos"]) == ["x.xlsx"]


def test_un_archivo_viejo_en_carpeta_vigente_no_se_borra(docs):
    hacer(docs / "RIT" / "Lista.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    r = an(docs)
    assert r["vencidos"] == [] and r["acciones"] == []


# ------------------------------------------------------------------ ejecución
def correr(docs, **k):
    k.setdefault("dry_run", False)
    k.setdefault("ahora", AHORA)
    return limpieza.ejecutar(docs, "ing@x", **k)


def test_simular_no_toca_nada(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    r = correr(docs, dry_run=True)
    assert len(r["moved"]) == 1 and (p / "Lista.xlsx").exists() and not (p / "OBSOLETO").exists()


def test_el_mas_antiguo_se_mueve_y_se_crea_obsoleto(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    r = correr(docs)
    assert not (p / "Lista.xlsx").exists() and (p / "OBSOLETO" / "Lista.xlsx").exists() and (p / "Lista - copia.xlsx").exists()
    assert r["errores"] == [] and r["limpieza"]


def test_usa_la_carpeta_de_obsoletos_que_ya_existe(docs):
    p = docs / "RIT"
    hacer(p / "Obsoletos" / "otro.xlsx", mtime=T0)
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    correr(docs)
    assert (p / "Obsoletos" / "Lista.xlsx").exists() and not (p / "OBSOLETO").exists()


def test_no_pisa_lo_que_ya_estaba_en_obsoleto(docs):
    p = docs / "RIT"
    hacer(p / "OBSOLETO" / "Lista.xlsx", [["VIEJO", "x", 1]], mtime=T0 - 999)
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    correr(docs)
    assert sorted(x.name for x in (p / "OBSOLETO").iterdir()) == ["Lista (2).xlsx", "Lista.xlsx"]
    from openpyxl import load_workbook
    assert load_workbook(p / "OBSOLETO" / "Lista.xlsx").active["A2"].value == "VIEJO"


def test_se_ejecuta_solo_lo_que_se_marca(docs):
    p = docs / "RIT"
    for base in ("A", "B", "C"):
        hacer(p / f"{base}.xlsx", mtime=T0)
        hacer(p / f"{base} - copia.xlsx", mtime=T0 + 9)
    r = an(docs)
    elegidas = [a["id"] for a in r["acciones"] if a["file"].endswith(("A.xlsx", "C.xlsx"))]
    res = correr(docs, acciones=elegidas)
    assert nombres(res["moved"]) == ["A.xlsx", "C.xlsx"]
    assert (p / "B.xlsx").exists() and not (p / "A.xlsx").exists()


def test_sin_nada_marcado_no_se_hace_nada(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    res = correr(docs, acciones=[])
    assert res["moved"] == [] and (p / "Lista.xlsx").exists() and res["limpieza"] is None


def test_una_accion_que_cambio_ya_no_se_ejecuta(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    ids = [a["id"] for a in an(docs)["acciones"]]
    hacer(p / "Lista.xlsx", [["AA1", "cambió", 7]], mtime=T0 + 5)          # alguien lo modificó mientras tanto
    res = correr(docs, acciones=ids)
    assert res["moved"] == [] and (p / "Lista.xlsx").exists() and res["omitidos"]


def test_una_limpieza_sin_marcar_toma_todo_lo_que_va_a_obsoleto_pero_no_la_papelera(docs):
    hacer(docs / "RIT" / "Lista.xlsx", mtime=T0)
    hacer(docs / "RIT" / "Lista - copia.xlsx", mtime=T0 + 9)
    viejo = hacer(docs / "RIT" / "OBSOLETO" / "viejo.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    res = correr(docs)
    assert len(res["moved"]) == 1 and res["vencidos"] == [] and viejo.exists()


def test_papelera_solo_con_lo_marcado_y_conserva_la_ruta(docs, tmp_path, monkeypatch):
    pap = tmp_path / "papelera_x"
    monkeypatch.setenv("PAPELERA_DIR", str(pap))
    v = hacer(docs / "RIT" / "OBSOLETO" / "viejo.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    nuevo = hacer(docs / "RIT" / "OBSOLETO" / "nuevo.xlsx", mtime=T0)
    ids = [x["id"] for x in an(docs)["vencidos"]]
    res = correr(docs, acciones=ids)
    assert nombres(res["vencidos"]) == ["viejo.xlsx"] and not v.exists() and nuevo.exists()
    en_papelera = list(pap.rglob("viejo.xlsx"))
    assert len(en_papelera) == 1 and "RIT" in en_papelera[0].parts
    assert dt.datetime.fromtimestamp(en_papelera[0].stat().st_mtime).year == 2001           # no se pierde la fecha


def test_la_papelera_no_se_vuelve_a_analizar(docs, monkeypatch):
    monkeypatch.setenv("PAPELERA_DIR", str(docs / "_papelera"))
    hacer(docs / "_papelera" / "x" / "OBSOLETO" / "v.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    assert an(docs)["vencidos"] == []


def test_deshacer_devuelve_todo_y_borra_la_carpeta_creada(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    v = hacer(p / "OBSOLETO" / "viejo.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    res = correr(docs, acciones=[a["id"] for a in an(docs)["acciones"] + an(docs)["vencidos"]])
    assert not v.exists() and not (p / "Lista.xlsx").exists()
    u = limpieza.deshacer(res["limpieza"], "ing@x")
    assert u["completa"] and u["vueltos"] == 2
    assert (p / "Lista.xlsx").exists() and v.exists()
    assert limpieza.limpiezas_recientes()[0]["revertida"]
    with pytest.raises(ValueError):
        limpieza.deshacer(res["limpieza"], "ing@x")                    # no se puede deshacer dos veces


def test_deshacer_no_pisa_lo_que_aparecio_despues(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    res = correr(docs)
    hacer(p / "Lista.xlsx", [["NUEVO", "x", 1]])
    u = limpieza.deshacer(res["limpieza"], "ing@x")
    assert not u["completa"] and u["errores"] and (p / "OBSOLETO" / "Lista.xlsx").exists()


def test_deshacer_rechaza_nombres_raros(docs):
    for malo in ("../../etc/passwd", "20260101_1", "", "x"):
        with pytest.raises((ValueError, LookupError)):
            limpieza.deshacer(malo, "ing@x")


# ------------------------------------------------------------------ casos para decidir
def caso(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", [["AA1", "uno", 1]], mtime=T0)
    hacer(p / "Lista (1).xlsx", [["AA1", "uno", 2]], mtime=T0 + 50)
    return p, an(docs)["conflictos"][0]


def test_elegir_cual_mantener(docs):
    p, c = caso(docs)
    res = correr(docs, decisiones=[{"id": c["id"], "mantener": ["RIT/Lista.xlsx"]}])
    assert nombres(res["decididos"]) == ["Lista (1).xlsx"] and (p / "Lista.xlsx").exists() and (p / "OBSOLETO" / "Lista (1).xlsx").exists()


def test_una_decision_incompleta_o_invalida_no_toca_nada(docs):
    p, c = caso(docs)
    for dec in ({"id": c["id"], "mantener": []}, {"id": c["id"], "mantener": ["RIT/Lista.xlsx", "RIT/Lista (1).xlsx"]},
                {"id": c["id"], "mantener": ["RIT/otra.xlsx"]}, {"id": "inventado", "mantener": ["RIT/Lista.xlsx"]},
                {"id": c["id"], "mantener": ["RIT/Lista.xlsx", "RIT/otra.xlsx"]}):          # uno válido y uno que no es del caso
        res = correr(docs, acciones=[], decisiones=[dec])
        assert res["decididos"] == [] and res["omitidos"], dec
    assert (p / "Lista.xlsx").exists() and (p / "Lista (1).xlsx").exists()


def test_mantener_todos_deja_de_preguntar_hasta_que_algo_cambie(docs):
    p, c = caso(docs)
    res = correr(docs, decisiones=[{"id": c["id"], "ignorar": True}])
    assert res["ignorados"] and (p / "Lista.xlsx").exists() and (p / "Lista (1).xlsx").exists()
    r = an(docs)
    assert r["conflictos"] == [] and r["ignorados"] == 1
    hacer(p / "Lista (1).xlsx", [["AA1", "uno", 3]], mtime=T0 + 99)                # si algo cambia, vuelve a aparecer
    assert len(an(docs)["conflictos"]) == 1


def test_un_caso_que_cambio_antes_de_decidir_no_se_ejecuta(docs):
    p, c = caso(docs)
    hacer(p / "Lista.xlsx", [["AA1", "uno", 9]], mtime=T0 + 7)
    res = correr(docs, decisiones=[{"id": c["id"], "mantener": ["RIT/Lista.xlsx"]}])
    assert res["decididos"] == [] and res["omitidos"] and (p / "Lista (1).xlsx").exists()


def test_comparar_muestra_las_celdas_distintas(docs):
    p, c = caso(docs)
    out = limpieza.comparar(docs, c["id"])
    assert out["total_diferencias"] == 1 and out["diferencias"][0]["celda"] == "C2" and sorted(out["diferencias"][0]["valores"]) == ["1", "2"]
    assert len(out["archivos"]) == 2 and out["archivos"][0]["vista"]
    with pytest.raises(LookupError):
        limpieza.comparar(docs, "no-existe")


def test_abrir_archivo_solo_dentro_de_las_carpetas(docs, tmp_path):
    hacer(docs / "RIT" / "Lista.xlsx")
    assert limpieza.archivo(docs, "RIT/Lista.xlsx")["name"] == "Lista.xlsx"
    for malo in ("../fuera.txt", "RIT/../../fuera.txt", "/etc/passwd", ""):
        with pytest.raises((ValueError, LookupError)):
            limpieza.archivo(docs, malo)
    with pytest.raises(LookupError):
        limpieza.archivo(docs, "RIT/no_esta.xlsx")


# ------------------------------------------------------------------ todo SERVPORT usa el mismo criterio de obsoleto
def test_la_busqueda_y_el_cambio_de_codigos_no_entran_a_ninguna_carpeta_obsoleta(docs):
    hacer(docs / "RIT" / "Lista.xlsx", [["COD1", "x", 1]], mtime=T0)
    for nombre in ("OBSOLETO", "Obsoletos", "RIT - codificacion OBSOLETA"):
        hacer(docs / "RIT" / nombre / "Vieja.xlsx", [["COD1", "x", 1]], mtime=T0)
    data, _ = engine.scan(docs)
    assert [p.name for p in data] == ["Lista.xlsx"]


# ------------------------------------------------------------------ servicios y rapidez
@pytest.fixture()
def usuarios(docs):
    from app import db, services
    from app.security import hash_password
    con = db.connect()
    for e, n, r in [("ab@x", "Abast", "Abastecimiento"), ("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia"), ("sis@x", "Nico", "Sistemas")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, r, hash_password("clave1234")))
    con.commit()
    con.close()
    return services, {k: services.get_user(k) for k in ("ab@x", "ing@x", "ger@x", "sis@x")}


def test_la_pantalla_no_lee_las_planillas_ni_resuelve_accesos(docs, usuarios, monkeypatch):
    services, u = usuarios
    hacer(docs / "RIT" / "Lista.xlsx", mtime=T0)
    def prohibido(*a, **k):
        raise AssertionError("la pantalla no debe leer el contenido de las planillas ni recorrer los accesos directos")
    monkeypatch.setattr(engine, "scan", prohibido)
    monkeypatch.setattr(engine, "discover", prohibido)
    monkeypatch.setattr(engine, "index_files", prohibido)
    st = services.revision_status(u["ing@x"])
    assert st["vigentes"] == 1 and st["por_limpiar"] == [] and st["conflictos"] == [] and "limpiezas" in st


def test_abrir_dos_veces_seguidas_reutiliza_el_analisis(docs, usuarios):
    services, u = usuarios
    hacer(docs / "RIT" / "Lista.xlsx", mtime=T0)
    limpieza.invalidar()
    a = services.revision_status(u["ing@x"])
    hacer(docs / "RIT" / "Lista - copia.xlsx", mtime=T0 + 9)
    b = services.revision_status(u["ing@x"])
    assert b["calculado"] == a["calculado"] and b["por_limpiar"] == []                  # sigue el análisis anterior...
    c = services.revision_status(u["ing@x"], forzar=True)
    assert len(c["por_limpiar"]) == 1                                                  # ...hasta que se pide volver a analizar


def test_cualquier_cambio_de_archivos_descarta_el_analisis_guardado(docs, usuarios):
    services, u = usuarios
    hacer(docs / "RIT" / "Lista.xlsx", mtime=T0)
    hacer(docs / "RIT" / "Lista - copia.xlsx", mtime=T0 + 9)
    assert len(services.revision_status(u["ing@x"])["por_limpiar"]) == 1
    services.run_cleanup(u["ing@x"], dry_run=False)
    assert services.revision_status(u["ing@x"])["por_limpiar"] == []


def test_permisos_de_la_pantalla_y_de_la_limpieza(docs, usuarios):
    from app.permissions import PermissionDenied
    services, u = usuarios
    with pytest.raises(PermissionDenied):
        services.revision_status(u["ab@x"])
    with pytest.raises(PermissionDenied):
        services.run_cleanup(u["ger@x"], dry_run=False)                      # Gerencia puede ver, no ejecutar
    with pytest.raises(PermissionDenied):
        services.undo_cleanup(u["ger@x"], "20260101_000000")
    assert services.revision_status(u["ger@x"])["puede_limpiar"] is False
    assert services.revision_status(u["ing@x"])["puede_limpiar"] is True


def test_servicio_auditoria_y_listas_invalidas(docs, usuarios):
    services, u = usuarios
    hacer(docs / "RIT" / "Lista.xlsx", mtime=T0)
    hacer(docs / "RIT" / "Lista - copia.xlsx", mtime=T0 + 9)
    with pytest.raises(ValueError):
        services.run_cleanup(u["ing@x"], dry_run=True, acciones="todas")
    with pytest.raises(ValueError):
        services.run_cleanup(u["ing@x"], dry_run=True, decisiones="x")
    res = services.run_cleanup(u["ing@x"], dry_run=False)
    assert len(res["moved"]) == 1
    assert any(a["action"] == "Limpieza de obsoletos" for a in services.list_audit(services.get_user("sis@x")))
    services.undo_cleanup(u["ing@x"], res["limpieza"])
    assert (docs / "RIT" / "Lista.xlsx").exists()


def test_modo_solo_lectura_no_ejecuta_ni_deshace(docs, usuarios, monkeypatch):
    services, u = usuarios
    hacer(docs / "RIT" / "Lista.xlsx", mtime=T0)
    hacer(docs / "RIT" / "Lista - copia.xlsx", mtime=T0 + 9)
    monkeypatch.setenv("READ_ONLY", "1")
    with pytest.raises(ValueError, match="solo lectura"):
        services.run_cleanup(u["ing@x"], dry_run=False)
    with pytest.raises(ValueError, match="solo lectura"):
        services.undo_cleanup(u["ing@x"], "20260101_000000")
    assert services.run_cleanup(u["ing@x"], dry_run=True)["moved"]


# ------------------------------------------------------------------ comprobaciones antes de mover y rapidez
def test_si_el_que_tenia_que_quedar_cambia_no_se_mueve_el_otro(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    ids = [a["id"] for a in an(docs)["acciones"]]
    orig = limpieza.analizar

    def analisis_viejo(*a, **k):                      # el análisis se hizo antes de que la copia desaparezca
        r = orig(*a, **k)
        (p / "Lista - copia.xlsx").unlink()
        return r
    limpieza_analizar = limpieza.analizar
    try:
        limpieza.analizar = analisis_viejo
        res = correr(docs, acciones=ids)
    finally:
        limpieza.analizar = limpieza_analizar
    assert res["moved"] == [] and (p / "Lista.xlsx").exists() and "cambió o ya no está" in res["errores"][0]["motivo"]


def test_copias_con_los_mismos_bytes_se_leen_una_sola_vez(docs, monkeypatch):
    p = docs / "RIT"
    base = hacer(p / "Lista.xlsx", [["AA1", "uno", 1]], mtime=T0)
    shutil.copy(base, p / "Lista - copia.xlsx")
    shutil.copy(base, p / "Lista (1).xlsx")
    fecha(p / "Lista - copia.xlsx", T0 + 9)
    fecha(p / "Lista (1).xlsx", T0 + 20)
    vistos = []
    real = limpieza._leer_celdas

    def contar(archivos):
        vistos.extend(a.ruta for a in archivos)
        return real(archivos)
    monkeypatch.setattr(limpieza, "_leer_celdas", contar)
    limpieza._FIRMAS.clear()
    r = an(docs)
    assert len(vistos) == 1 and len(r["acciones"]) == 2          # tres copias iguales: se leyó una y las dos más viejas van a OBSOLETO
    vistos.clear()
    an(docs)
    assert vistos == []                                          # sin cambios no se vuelve a leer nada


def test_un_archivo_que_cambio_se_vuelve_a_leer(docs):
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", [["AA1", "uno", 1]], mtime=T0)
    hacer(p / "Lista - copia.xlsx", [["AA1", "uno", 1]], mtime=T0 + 9)
    assert len(an(docs)["acciones"]) == 1
    hacer(p / "Lista - copia.xlsx", [["AA1", "uno", 2]], mtime=T0 + 30)
    r = an(docs)
    assert r["acciones"] == [] and len(r["conflictos"]) == 1


# ------------------------------------------------------------------ la pantalla
HTML = (Path(__file__).resolve().parents[1] / "app" / "static" / "index.html").read_text(encoding="utf-8")


def test_la_pantalla_manda_lo_marcado_y_las_decisiones():
    assert "V.revisiones" in HTML and "'/api/cleanup', { dry_run: false, acciones: s.acciones, decisiones: s.decisiones }" in HTML
    for k in ("data-lacc", "data-lven", "data-lmov", "data-lign", "limp-run", "limp-do", "limp-diff", "limp-open", "limp-copy", "limp-undo-do", "limp-reanalizar"):
        assert k in HTML, k
    assert "/api/cleanup/comparar" in HTML and "/api/cleanup/archivo" in HTML and "/api/cleanup/deshacer" in HTML
    assert "pisando duplicados" not in HTML and "docleanup" not in HTML                # el texto y el botón viejos ya no están
    # los de más de 10 años no vienen marcados: se eligen a mano
    assert "LIMP.ven = new Set()" in HTML


def test_el_javascript_de_la_pantalla_no_tiene_errores_de_sintaxis(tmp_path):
    import re
    if not shutil.which("node"):
        pytest.skip("falta node")
    js = max(re.findall(r"<script[^>]*>(.*?)</script>", HTML, re.S), key=len)
    f = tmp_path / "app.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ------------------------------------------------------------------ no esperar al índice del portal
def test_el_analisis_no_espera_el_candado_del_indice_del_portal(docs):
    """Con el portal actualizando su índice (candado tomado), abrir la pantalla no debe quedarse esperando."""
    import threading
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", [["AA1", "uno", 1]], mtime=T0)
    hacer(p / "Lista - copia.xlsx", [["AA1", "uno", 1]], mtime=T0 + 9)
    limpieza._FIRMAS.clear()
    tomado, listo = threading.Event(), threading.Event()

    def retener():
        with engine._IDX_LOCK:
            tomado.set()
            listo.wait(30)
    t = threading.Thread(target=retener, daemon=True)
    t.start()
    assert tomado.wait(5)
    resultado = []
    h = threading.Thread(target=lambda: resultado.append(an(docs)), daemon=True)
    h.start()
    h.join(20)
    listo.set()
    t.join(5)
    assert resultado and len(resultado[0]["acciones"]) == 1, "el análisis quedó esperando el candado del índice"


def test_abrir_la_pantalla_muestra_lo_ultimo_al_instante_y_actualiza_por_detras(docs, usuarios, monkeypatch):
    services, u = usuarios
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    limpieza.invalidar()
    a = services.revision_status(u["ing@x"])                          # la primera vez calcula
    assert a["por_limpiar"] == [] and not a["actualizando"]
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    monkeypatch.setattr(limpieza, "TTL_ANALISIS", 0)                  # el análisis guardado ya venció
    import threading
    hechos = threading.Event()
    real = limpieza._analizar_ahora

    def lento(*x, **k):
        r = real(*x, **k)
        hechos.set()
        return r
    monkeypatch.setattr(limpieza, "_analizar_ahora", lento)
    b = services.revision_status(u["ing@x"])
    assert b["por_limpiar"] == [] and b["actualizando"]               # devuelve lo anterior sin esperar
    assert hechos.wait(20)
    for _ in range(100):                                              # y el nuevo queda listo enseguida
        if not limpieza._ACTUALIZANDO.get(limpieza._clave_cache(settings_docs(docs)), False):
            break
        time.sleep(0.05)
    monkeypatch.setattr(limpieza, "TTL_ANALISIS", 90)
    c = services.revision_status(u["ing@x"])
    assert len(c["por_limpiar"]) == 1 and not c["actualizando"]


def settings_docs(docs):
    from app.config import settings
    return settings.docs_root


def test_despues_de_reiniciar_se_muestra_el_ultimo_analisis_sin_recorrer_todo_otra_vez(docs, usuarios, monkeypatch):
    services, u = usuarios
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    limpieza.invalidar()
    a = services.revision_status(u["ing@x"])
    assert len(a["por_limpiar"]) == 1 and limpieza._archivo_ultimo().exists()
    limpieza._CACHE.clear()                                   # como si se reiniciara el portal: la memoria queda vacía, el disco no
    import threading
    hecho, soltar = threading.Event(), threading.Event()
    real = limpieza._analizar_ahora

    def lento(*x, **k):
        hecho.set()
        soltar.wait(20)                                       # el recorrido nuevo tarda
        return real(*x, **k)
    monkeypatch.setattr(limpieza, "_analizar_ahora", lento)
    b = services.revision_status(u["ing@x"])                  # no espera: devuelve lo del disco
    assert len(b["por_limpiar"]) == 1 and b["actualizando"]
    assert hecho.wait(10)
    soltar.set()
    clave = limpieza._clave_cache(docs)
    t_fin = time.monotonic() + 20
    while limpieza._ACTUALIZANDO.get(clave, False) and time.monotonic() < t_fin:      # que el hilo termine ANTES de que se deshaga el aislamiento de la prueba:
        time.sleep(0.05)                                                              # si no, guardaría el análisis en la carpeta data REAL del portal


def test_dos_pedidos_a_la_vez_comparten_el_mismo_recorrido_de_z(docs, monkeypatch):
    """Salir de la pantalla y volver a entrar mientras analiza NO arranca otro recorrido de Z: engancha el que ya está corriendo."""
    import threading
    _par_con_revision_vieja(docs)
    limpieza.invalidar()
    llamadas, soltar, real = [], threading.Event(), limpieza._analizar_ahora

    def lento(*a, **k):
        llamadas.append(1)
        soltar.wait(15)
        return real(*a, **k)
    monkeypatch.setattr(limpieza, "_analizar_ahora", lento)
    res = []
    hilos = [threading.Thread(target=lambda: res.append(limpieza.analizar(docs, forzar=True))) for _ in range(3)]
    for h in hilos:
        h.start()
    t_fin = time.monotonic() + 10
    while not llamadas and time.monotonic() < t_fin:
        time.sleep(0.02)
    time.sleep(0.3)                                           # los otros dos ya están esperando al primero
    soltar.set()
    for h in hilos:
        h.join(20)
    assert len(llamadas) == 1 and len(res) == 3 and all(r is res[0] for r in res) and len(res[0]["acciones"]) == 1
    assert not limpieza._EN_CURSO                             # no queda nada «en marcha»


def test_si_el_recorrido_compartido_falla_fallan_los_que_esperaban_y_el_siguiente_arranca_de_cero(docs, monkeypatch):
    import threading
    _par_con_revision_vieja(docs)
    limpieza.invalidar()
    soltar, real, errores = threading.Event(), limpieza._analizar_ahora, []

    def roto(*a, **k):
        soltar.wait(15)
        raise RuntimeError("se cayó la red")

    def pedir():
        try:
            limpieza.analizar(docs, forzar=True)
        except RuntimeError as e:
            errores.append(str(e))
    monkeypatch.setattr(limpieza, "_analizar_ahora", roto)
    hilos = [threading.Thread(target=pedir) for _ in range(2)]
    for h in hilos:
        h.start()
    time.sleep(0.4)
    soltar.set()
    for h in hilos:
        h.join(20)
    assert errores == ["se cayó la red", "se cayó la red"] and not limpieza._EN_CURSO
    monkeypatch.setattr(limpieza, "_analizar_ahora", real)
    assert len(limpieza.analizar(docs, forzar=True)["acciones"]) == 1            # la próxima vez se recorre de nuevo, sin quedar trabada


def test_la_pantalla_reutiliza_el_pedido_que_ya_esta_en_marcha():
    """Para CUALQUIER pantalla: un GET idéntico que todavía no volvió se reutiliza (una sola tarjeta, un solo trabajo en el servidor);
    un POST/PUT/DELETE descarta lo que estaba en vuelo para que lo siguiente vea el cambio."""
    assert "API_VUELO" in HTML and "API_VUELO.has(" in HTML and "API_VUELO.clear()" in HTML


def test_el_analisis_informa_su_avance_real_en_la_barra_de_tareas(docs, monkeypatch):
    """La tarjeta «Abriendo Revisiones y obsoletos» muestra el avance de SU propio recorrido (carpetas), no el del índice de planillas."""
    from app import progreso
    progreso.vaciar_para_pruebas()
    _par_con_revision_vieja(docs)
    limpieza.invalidar()
    visto, real = [], progreso.avanzar
    monkeypatch.setattr(progreso, "avanzar", lambda id, hecho=None, total=None, etapa=None: (visto.append((id, hecho, total)), real(id, hecho, total, etapa))[1])
    r = limpieza.analizar(docs, forzar=True)
    carpetas = [(h, t) for i, h, t in visto if i == "revisiones" and t]          # los avances del recorrido (el último paso, de comparación, no lleva total)
    assert carpetas and carpetas[-1][0] == r["carpetas"] > 0                     # termina contando todas las carpetas
    assert all(a[0] <= b[0] for a, b in zip(carpetas, carpetas[1:])) and all(t >= h for h, t in carpetas)     # solo sube y el total nunca queda por debajo
    t = [x for x in progreso.listar()["tareas"] if x["id"] == "revisiones"][0]
    assert t["estado"] == "listo" and "vigentes" in t["mensaje"]


def test_si_el_analisis_falla_la_tarjeta_queda_en_error_y_no_colgada(docs, monkeypatch):
    from app import progreso
    progreso.vaciar_para_pruebas()
    limpieza.invalidar()

    def roto(*a, **k):
        raise RuntimeError("se cayó la red")
    monkeypatch.setattr(limpieza, "_analizar_ahora", roto)
    with pytest.raises(RuntimeError):
        limpieza.analizar(docs, forzar=True)
    t = [x for x in progreso.listar()["tareas"] if x["id"] == "revisiones"][0]
    assert t["estado"] == "error" and not progreso.en_curso("revisiones")


def test_cada_pantalla_muestra_el_avance_de_su_propia_tarea_y_no_esconde_la_del_indice():
    """Antes Revisiones tomaba el avance del índice y ocultaba su tarjeta: parecía que el índice no arrancaba y que Revisiones no avanzaba."""
    assert "[/^\\/api\\/revisions/, 'Abriendo Revisiones y obsoletos', 'revisiones']" in HTML
    assert "adopta: v.tarea" in HTML and "adoptadas.has(t.id)" in HTML and "adopta === 'indice'" not in HTML


def test_despues_de_limpiar_no_queda_un_analisis_viejo_en_disco(docs, usuarios):
    services, u = usuarios
    p = docs / "RIT"
    hacer(p / "Lista.xlsx", mtime=T0)
    hacer(p / "Lista - copia.xlsx", mtime=T0 + 9)
    services.revision_status(u["ing@x"], forzar=True)
    assert limpieza._archivo_ultimo().exists()
    services.run_cleanup(u["ing@x"], dry_run=False)
    assert not limpieza._archivo_ultimo().exists()


def test_un_par_que_no_se_pudo_leer_no_aparece_tambien_como_caso_para_decidir(docs, monkeypatch):
    """xls + xlsx de la misma revisión: si el .xls no se puede leer, queda en «no se analizaron» (con el motivo) y no como conflicto."""
    p = docs / "MODULOS" / "CH500"
    hacer(p / "LDM-CH500U060AAA-D1V1R1.xlsx", mtime=T0)
    (p / "LDM-CH500U060AAA-D1V1R1.xls").write_bytes(b"no es una planilla")
    fecha(p / "LDM-CH500U060AAA-D1V1R1.xls", T0 + 30)
    monkeypatch.setattr(engine, "find_soffice", lambda: None)
    limpieza._FIRMAS.clear()
    r = an(docs)
    assert r["conflictos"] == [] and r["acciones"] == []
    assert any("falta LibreOffice" in o["motivo"] for o in r["omitidos"])


def test_la_pantalla_marca_lo_que_va_a_obsoleto_tambien_en_los_casos_para_decidir():
    assert "data-lmov" in HTML and "A OBSOLETO</label>" in HTML and "data-lkeep" not in HTML


# ------------------------------------------------------------------ cortes de red: no dar por revisado lo que no se abrió
def _scandir_que_falla(monkeypatch, carpeta, veces):
    real = os.scandir
    cuenta = {"n": 0}

    def falso(p, *a, **k):
        if Path(p).name == carpeta:
            cuenta["n"] += 1
            if cuenta["n"] <= veces:
                raise FileNotFoundError(2, "red caída", str(p))
        return real(p, *a, **k)
    monkeypatch.setattr(os, "scandir", falso)
    monkeypatch.setattr(limpieza, "PAUSAS_REINTENTO", (0, 0, 0))
    return cuenta


def _par_con_revision_vieja(docs):
    p = docs / "TRANSFORMADORES" / "ATT30K003AA"
    hacer(p / "HC-ATT30K001AA-D1V1R1.xlsx", mtime=T0)
    hacer(p / "HC-ATT30K001AA-D1V1R2.xlsx", mtime=T0 + 60)


def test_un_corte_de_red_breve_se_reintenta_y_la_carpeta_se_analiza(docs, monkeypatch):
    _par_con_revision_vieja(docs)
    _scandir_que_falla(monkeypatch, "ATT30K003AA", veces=2)           # falla 2 veces y a la tercera abre
    r = an(docs)
    assert r["sin_abrir"] == 0 and len(r["acciones"]) == 1 and r["omitidos"] == []


def test_si_la_carpeta_no_abre_el_analisis_queda_marcado_incompleto_y_no_se_guarda(docs, monkeypatch):
    _par_con_revision_vieja(docs)
    limpieza.invalidar()
    with monkeypatch.context() as red_caida:      # solo se deshace la red caída. NO usar monkeypatch.undo(): también borra el aislamiento de DATA_DIR del conftest
        _scandir_que_falla(red_caida, "ATT30K003AA", veces=99)
        r = limpieza.analizar(docs, forzar=True)
        assert r["sin_abrir"] == 1 and r["acciones"] == []
        assert any(o.get("sin_abrir") and "no se analizó" in o["motivo"] for o in r["omitidos"])
        assert not limpieza._archivo_ultimo().exists()                   # un análisis incompleto no queda como «lo último»
    monkeypatch.setattr(limpieza, "PAUSAS_REINTENTO", (0, 0, 0))
    r2 = limpieza.analizar(docs, forzar=True)
    assert r2["sin_abrir"] == 0 and len(r2["acciones"]) == 1


def test_el_analisis_incompleto_se_rehace_pronto(docs, monkeypatch):
    _par_con_revision_vieja(docs)
    limpieza.invalidar()
    _scandir_que_falla(monkeypatch, "ATT30K003AA", veces=99)
    limpieza.analizar(docs, forzar=True)
    clave = limpieza._clave_cache(docs)
    monto, _g, _r = limpieza._CACHE[clave]
    assert time.monotonic() - monto >= limpieza.TTL_ANALISIS - limpieza.TTL_INCOMPLETO - 1     # ya casi vencido: la próxima vez se rehace


def test_la_pantalla_avisa_cuando_el_analisis_esta_incompleto():
    assert "Análisis incompleto" in HTML and "s.sin_abrir" in HTML


# ------------------------------------------------------------------ lo que no se pudo leer / abrir / analizar, con su razón
def test_los_omitidos_se_clasifican_con_su_razon():
    om = [{"file": "UPS", "motivo": "no se pudo abrir la carpeta (FileNotFoundError): no se analizó lo que hay adentro", "sin_abrir": True},
          {"file": "a.xlsx", "motivo": "abierto por otra persona"},
          {"file": "b.ods", "motivo": "parece haber copias, pero no se pudo leer el contenido de b.ods, c.xls: no se movió nada"},
          {"file": "c.pdf", "motivo": "no se pudo leer (PermissionError)"},
          {"file": "d", "motivo": "otra cosa"},
          {"file": "e", "motivo": "no se pudo abrir la carpeta (PermissionError)"}]
    cats = [o["categoria"] for o in limpieza.clasificar_omitidos(om)]
    assert cats == ["sin_abrir", "abierto", "ilegible", "no_leido", "otro", "sin_abrir"]
    assert all(c in {x[0] for x in limpieza.CATEGORIAS_OMITIDOS} for c in cats)
    assert all(q and h for _i, _t, q, h in limpieza.CATEGORIAS_OMITIDOS)                 # cada categoría explica qué pasó y qué hacer


def test_la_pantalla_muestra_que_no_se_pudo_leer_con_el_motivo_y_que_hacer():
    for texto in ("Lo que no se pudo leer, abrir o analizar", "categorias_omitidos", "Qué pasó:", "Qué hacer:", 'id="limp-omitidos"', "sin analizar (ver motivo)"):
        assert texto in HTML


def test_el_estado_de_la_pantalla_trae_los_omitidos_clasificados(docs, monkeypatch):
    from app import services
    monkeypatch.setattr(engine, "_tomado_ahora", lambda p: True)          # Excel lo tiene abierto de verdad (en Windows una marca sola ya no alcanza)
    p = docs / "X" / "abierto"
    hacer(p / "A_L1V1R0.xlsx", mtime=T0)
    hacer(p / "A_L1V1R1.xlsx", mtime=T0 + 60)
    (p / "~$A_L1V1R0.xlsx").write_bytes(b"x")
    limpieza.invalidar()
    out = services.revision_status({"role": "Sistemas", "email": "t@t"}, forzar=True)
    assert out["omitidos"] and out["omitidos"][0]["categoria"] == "abierto"
    assert {c["id"] for c in out["categorias_omitidos"]} >= {"sin_abrir", "abierto", "ilegible"}


def test_el_recorrido_abre_las_carpetas_en_paralelo_y_da_el_mismo_resultado(docs, monkeypatch):
    import threading
    for i in range(12):
        hacer(docs / f"P{i}" / "sub" / f"X{i}_L1V1R0.xlsx", mtime=T0)
        hacer(docs / f"P{i}" / "sub" / f"X{i}_L1V1R1.xlsx", mtime=T0 + 5)
    r1 = an(docs)
    hilos = set()
    real = limpieza._abrir_carpeta

    def con_pausa(d):
        hilos.add(threading.current_thread().name)
        time.sleep(0.02)                                     # como la espera de la red
        return real(d)
    monkeypatch.setattr(limpieza, "_abrir_carpeta", con_pausa)
    r2 = an(docs)
    assert len(hilos) > 1                                     # se usaron varios hilos
    assert [a["file"] for a in r1["acciones"]] == [a["file"] for a in r2["acciones"]] and len(r2["acciones"]) == 12
    assert r1["vigentes"] == r2["vigentes"]


def test_la_pantalla_dice_cuando_no_se_salto_nada_y_el_analisis_cuenta_las_carpetas(docs):
    hacer(docs / "A" / "X_L1V1R0.xlsx", mtime=T0)
    r = an(docs)
    assert r["omitidos"] == [] and r["carpetas"] >= 2
    assert "Se pudo abrir y leer todo." in HTML and "no se salteó nada" in HTML
