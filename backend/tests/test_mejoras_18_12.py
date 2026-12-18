"""Mejoras del 18/12: más de 5 revisiones (la vigente + 4 obsoletas), espacio a liberar, lo de más de 10 años solo en carpetas de obsoletos,
marcas de «abierto» huérfanas, reintento de pedidos y sugerencias sin cambio de versión."""
import datetime as dt
import json
import os
import time

import pytest
from openpyxl import Workbook, load_workbook

from app import engine, limpieza

AHORA = dt.datetime(2026, 12, 18, 12, 0, 0)
T0 = time.time() - 40 * 86400


def hacer(path, mtime=None, filas=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Items"
    ws.append(["Codigo", "Descripcion", "Cantidad"])
    for r in filas or [["AA1", "uno", 1]]:
        ws.append(r)
    wb.save(path)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


@pytest.fixture()
def docs(tmp_path, monkeypatch):
    d = tmp_path / "docs"
    d.mkdir()
    monkeypatch.setenv("DOCS_ROOT", str(d))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXTRA_ROOTS", "")
    monkeypatch.setenv("PAPELERA_DIR", str(tmp_path / "papelera"))
    from app import db
    db.init_db()
    limpieza.invalidar()
    return d


def an(docs):
    return limpieza.analizar(docs, forzar=True, ahora=AHORA)


def con_revisiones(docs, vigente, obsoletas, base="MDA100_L1V1R{r}_01-01-25.xlsx"):
    carpeta = docs / "MODULOS" / "MDA100"
    hacer(carpeta / base.format(r=vigente), mtime=T0)
    for r in obsoletas:
        hacer(carpeta / "OBSOLETO" / base.format(r=r), mtime=T0 - r * 100)
    return carpeta


# ---------------------------------------------------------------- más de 5 revisiones
def test_con_seis_revisiones_la_obsoleta_mas_vieja_sobra(docs):
    con_revisiones(docs, 5, [0, 1, 2, 3, 4])                 # vigente R5 + 5 obsoletas: sobra la R0
    r = an(docs)
    assert [x["revision"] for x in r["excedentes"]] == [0]
    assert r["excedentes"][0]["file"].endswith("MDA100_L1V1R0_01-01-25.xlsx")
    assert r["espacio"]["excedentes"] == r["excedentes"][0]["tam"] > 0
    assert r["espacio"]["total"] == r["espacio"]["excedentes"] + r["espacio"]["vencidos"]


def test_con_cinco_revisiones_no_sobra_nada(docs):
    con_revisiones(docs, 4, [0, 1, 2, 3])                    # vigente + 4 obsoletas = 5
    assert an(docs)["excedentes"] == []


def test_con_muchas_revisiones_quedan_las_cuatro_mas_nuevas(docs):
    con_revisiones(docs, 9, [0, 1, 2, 3, 4, 5, 6, 7, 8])
    assert sorted(x["revision"] for x in an(docs)["excedentes"]) == [0, 1, 2, 3, 4]


def test_sin_la_vigente_no_se_borra_nada(docs):
    carpeta = docs / "MODULOS" / "MDA100"
    for r in range(8):
        hacer(carpeta / "OBSOLETO" / f"MDA100_L1V1R{r}_01-01-25.xlsx", mtime=T0)
    assert an(docs)["excedentes"] == []


def test_otra_version_no_cuenta_como_revision(docs):
    carpeta = con_revisiones(docs, 2, [0, 1])
    for r in range(6):                                       # L1V2: otra versión, con otra vigente
        hacer(carpeta / "OBSOLETO" / f"MDA100_L1V2R{r}_01-01-25.xlsx", mtime=T0)
    assert an(docs)["excedentes"] == []                      # esa versión no tiene vigente: no se toca


def test_los_excedentes_van_a_la_papelera_solo_si_se_marcan_y_se_calcula_el_espacio(docs):
    carpeta = con_revisiones(docs, 5, [0, 1, 2, 3, 4])
    r = an(docs)
    sobra = carpeta / "OBSOLETO" / "MDA100_L1V1R0_01-01-25.xlsx"
    sin_marcar = limpieza.ejecutar(docs, "ing@x", dry_run=False, ahora=AHORA)
    assert sobra.exists() and sin_marcar["vencidos"] == []
    simul = limpieza.ejecutar(docs, "ing@x", acciones=[r["excedentes"][0]["id"]], dry_run=True, ahora=AHORA)
    assert simul["liberado_bytes"] == r["excedentes"][0]["tam"] and sobra.exists()
    res = limpieza.ejecutar(docs, "ing@x", acciones=[r["excedentes"][0]["id"]], dry_run=False, ahora=AHORA)
    assert not sobra.exists() and res["liberado_bytes"] == r["excedentes"][0]["tam"]
    assert len(list((docs.parent / "papelera").rglob("MDA100_L1V1R0_01-01-25.xlsx"))) == 1
    assert (carpeta / "OBSOLETO" / "MDA100_L1V1R1_01-01-25.xlsx").exists()
    # se puede deshacer
    u = limpieza.deshacer(res["limpieza"], "ing@x")
    assert u["completa"] and sobra.exists()


def test_lo_de_mas_de_10_anios_fuera_de_obsoletos_no_se_toca(docs):
    viejo = hacer(docs / "RIT" / "Lista.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    fuera = hacer(docs / "RIT" / "OtraLista_L1V1R0_01-01-01.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    dentro = hacer(docs / "RIT" / "OBSOLETO" / "viejo.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    r = an(docs)
    assert [x["file"].split("/")[-1] for x in r["vencidos"]] == ["viejo.xlsx"]
    res = limpieza.ejecutar(docs, "ing@x", acciones=[x["id"] for x in r["vencidos"]], dry_run=False, ahora=AHORA)
    assert viejo.exists() and fuera.exists() and not dentro.exists() and len(res["vencidos"]) == 1


def test_un_excedente_que_ya_es_de_mas_de_10_anios_no_se_cuenta_dos_veces(docs):
    carpeta = con_revisiones(docs, 5, [1, 2, 3, 4])
    hacer(carpeta / "OBSOLETO" / "MDA100_L1V1R0_01-01-25.xlsx", mtime=dt.datetime(2001, 1, 1).timestamp())
    r = an(docs)
    assert len(r["vencidos"]) == 1 and r["excedentes"] == []
    assert r["espacio"]["archivos"] == 1


# ---------------------------------------------------------------- marcas de «abierto»
def test_marca_huerfana_de_excel_no_cuenta_como_abierto(docs):
    p = hacer(docs / "RIT" / "Lista_L1V1R1_01-01-25.xlsx", mtime=T0)
    hacer(docs / "RIT" / "Lista_L1V1R0_01-01-25.xlsx", mtime=T0 - 99)
    (docs / "RIT" / "~$Lista_L1V1R0_01-01-25.xlsx").write_bytes(b"\x04Ana" + b" " * 50)
    r = an(docs)
    # en Linux no se puede comprobar el bloqueo real: se asume abierto (seguro). En Windows una marca huérfana ya no cuenta.
    if os.name == "nt":
        assert len(r["acciones"]) == 1
    else:
        assert all("abierto por otra persona" in o["motivo"] for o in r["omitidos"]) and p.exists()


def test_motivo_incluye_dueno_de_la_marca(docs):
    hacer(docs / "RIT" / "Lista_L1V1R1_01-01-25.xlsx", mtime=T0)
    hacer(docs / "RIT" / "Lista_L1V1R0_01-01-25.xlsx", mtime=T0 - 99)
    (docs / "RIT" / "~$Lista_L1V1R0_01-01-25.xlsx").write_bytes(bytes([3]) + b"Ana" + b" " * 50)
    if os.name == "nt":
        pytest.skip("en Windows el estado depende del bloqueo real del archivo")
    r = an(docs)
    assert any("Ana" in o["motivo"] for o in r["omitidos"])


# ---------------------------------------------------------------- pedidos: motivo, reintento y sugerencias sin cambiar de revisión
@pytest.fixture()
def pedidos(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    monkeypatch.setenv("DOCS_ROOT", str(docs))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXTRA_ROOTS", "")
    from app import db, services
    from app.security import hash_password
    db.init_db()
    con = db.connect()
    for e, n, rol in [("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, rol, hash_password("clave1234")))
    con.commit()
    con.close()
    for c in ("MDA100", "MDA200"):
        carpeta = docs / "MODULOS" / c
        hacer(carpeta / f"{c}_L1V1R0_01-01-25.xlsx", mtime=T0, filas=[["DIS206AA", "x", 1]])
    return services, {k: services.get_user(k) for k in ("ing@x", "ger@x")}, docs


def test_un_archivo_que_falla_dice_por_que_y_se_reintenta(pedidos, monkeypatch):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev", "reason": "x"})
    real = engine.backup_file

    def falla(root, path, bdir):
        if "MDA200" in str(path):
            e = PermissionError(13, "denegado")
            e.winerror = 32                                      # winerror 32: lo tiene abierto otro equipo (en Windows lo pone el sistema)
            raise e
        return real(root, path, bdir)

    with monkeypatch.context() as m:
        m.setattr(engine, "backup_file", falla)
        o = services.approve(u["ger@x"], o["id"], "ok")
    assert o["status"] == "parcial"
    assert len(o["result"]["done"]) == 1 and len(o["result"]["failed"]) == 1
    f = o["result"]["failed"][0]
    assert "abierto en otro equipo" in f["why"] and f["detalle"].startswith("PermissionError")
    # ya se solucionó: reintentar hace solo lo que faltaba
    o = services.reintentar(u["ger@x"], o["id"])
    assert o["status"] == "completado", o["result"]
    assert len(o["result"]["done"]) == 2 and o["result"]["failed"] == []
    nombres = sorted(p.name for p in (docs / "MODULOS").rglob("*.xlsx") if "OBSOLETO" not in p.parts)
    assert [n.split("_")[1] for n in nombres] == ["L1V1R1", "L1V1R1"]       # nada de R2: el archivo que ya estaba hecho no se repite


def test_solo_se_reintenta_lo_que_fallo(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    o = services.approve(u["ger@x"], o["id"])
    assert o["status"] == "completado"
    with pytest.raises(ValueError, match="Solo se reintentan"):
        services.reintentar(u["ger@x"], o["id"])


def test_error_total_se_marca_con_motivo_y_se_puede_reintentar(pedidos, monkeypatch):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    with monkeypatch.context() as m:
        m.setattr(engine, "simulate_scope", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("se cortó la VPN")))
        with pytest.raises(TimeoutError):
            services.approve(u["ger@x"], o["id"])
    o = services.get_order(u["ger@x"], o["id"])
    assert o["status"] == "falló"
    assert "conexión con Z:" in o["result"]["failed"][0]["why"]
    o = services.reintentar(u["ger@x"], o["id"])
    assert o["status"] == "completado" and len(o["result"]["done"]) == 2


def test_aprobar_en_segundo_plano_contesta_enseguida(pedidos, monkeypatch):
    services, u, docs = pedidos
    monkeypatch.setenv("APROBAR_SEGUNDO_PLANO", "1")
    o = services.create_order(u["ing@x"], "codigo", {"from": "DIS206AA", "to": "DIS206ZZ", "rev_mode": "rev"})
    o = services.approve(u["ger@x"], o["id"])
    assert o["status"] in ("ejecutando", "completado")
    for _ in range(100):
        o = services.get_order(u["ger@x"], o["id"])
        if o["status"] != "ejecutando":
            break
        time.sleep(0.1)
    assert o["status"] == "completado" and len(o["result"]["done"]) == 2


def test_sugerencias_no_cambian_version_ni_revision(pedidos):
    services, u, docs = pedidos
    o = services.create_order(u["ing@x"], "reemplazos", {"code": "DIS206AA", "alts": "DIS206BA", "planillas": True, "rev_mode": "ver"})
    assert "rev_mode" not in o["params"]
    o = services.approve(u["ger@x"], o["id"])
    assert o["status"] == "completado", o["result"]
    assert not list((docs / "MODULOS").rglob("OBSOLETO"))
    f = docs / "MODULOS" / "MDA100" / "MDA100_L1V1R0_01-01-25.xlsx"
    assert f.exists() and [p.name for p in f.parent.iterdir()] == [f.name]
    assert "Sugerencias" in [c.value for c in load_workbook(f)["Items"][1]]
    services.revert(u["ger@x"], o["id"])
    assert "Sugerencias" not in [c.value for c in load_workbook(f)["Items"][1]]


def test_motivos_legibles():
    from app import services
    assert "VPN" in services._porque(TimeoutError("x"))[0]
    assert "dañado" in services._porque(__import__("zipfile").BadZipFile("File is not a zip file"))[0]
    assert services._porque(FileNotFoundError("x"))[0].startswith("el archivo o su carpeta")
    assert services._porque(RuntimeError("algo"))[0] == "algo"
    assert services._porque(KeyError("k"))[0].startswith("error inesperado (KeyError)")
