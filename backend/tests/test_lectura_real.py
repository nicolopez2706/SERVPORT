"""Lo que mostró la primera búsqueda real con Z: y Drive (21/12): accesos directos a Google cuya carpeta de Drive cambió de nombre, planillas
abiertas por alguien que igual se pueden leer, marcas de bloqueo viejas, archivos dañados y .xls con el mismo nombre que se pisaban al convertirse."""
import os
import sys
import time
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_google_indice import HOJA, RAIZ_G, cred, env  # noqa: E402,F401


def _acceso_roto(docs, links, carpeta, destino):
    p = docs / carpeta / (PureWindowsPath(destino).name + " - Acceso directo.lnk")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(links.build_lnk(RAIZ_G + "\\" + destino))
    return p


def test_acceso_con_la_carpeta_de_drive_renombrada_se_encuentra_por_nombre(cred, monkeypatch):
    engine, services, G, goo, docs, _ = cred
    from app import links
    monkeypatch.setenv("GOOGLE_DRIVE_COMPLETO", "0")                              # solo los accesos directos (con toda la unidad, ver abajo)
    (docs / "MODULOS/MDA100/LDM-MDA100.gsheet - Acceso directo.lnk").unlink()
    _acceso_roto(docs, links, "MODULOS/MDA100", r"06 - MODULOS\MDA (Modulos de Alarma)\MDA100\LDM-MDA100.gsheet")   # la carpeta ahora se llama «MDA»
    _acceso_roto(docs, links, "MODULOS/MDA100", r"06 - MODULOS\MDA\MDA100\NO-EXISTE.gsheet")
    data, skipped = engine.scan(docs)
    assert [i["file"] for i in engine.search_full(docs, "SOLOGOO1")["items"]] == ["MODULOS/MDA100/LDM-MDA100.gsheet"]
    _, _, d = engine._scan_snap(docs)
    g = next(iter(d["google"].values()))
    assert g["id"] == HOJA and "ya no existe" in g["acceso_roto"]
    assert [s["why"] for s in skipped if "NO-EXISTE" in s["file"]] == ["Google Sheets: el acceso directo está roto: «NO-EXISTE» no está en Drive con ese nombre (¿la renombraron o la borraron?)"]
    assert sum(1 for m, p in goo.llamadas if p == "/drive/v3/files") == 1       # con el mapa de la unidad alcanza: no se pregunta carpeta por carpeta
    rep = engine.links_report(docs)
    roto = next(i for i in rep["items"] if "MDA (Modulos de Alarma)" in str(i["raw"]))
    assert roto["status"] == "roto" and "06 - MODULOS/MDA/MDA100/LDM-MDA100" in roto["note"]       # y dice dónde está ahora
    monkeypatch.setenv("GOOGLE_DRIVE_COMPLETO", "1")                              # con toda la unidad en el índice, un acceso roto no esconde nada
    engine.reset_cache()
    G._arbol.update(momento=0.0, datos=None)
    _, skipped = engine.scan(docs)
    assert not [s for s in skipped if "NO-EXISTE" in s["file"]]


def test_planilla_abierta_se_lee_y_la_marca_vieja_dice_desde_cuando(env, monkeypatch):
    engine, services, G, goo, docs, _ = env
    monkeypatch.setattr(engine, "_tomado_ahora", lambda p: True)
    marca = docs / "MODULOS/MDA100/.~lock.MDA100_L1V1R0_14-07-22.xlsx#"
    marca.write_text("Luca,PC12,/home/luca,01.03.2023 10:00,file:///x;")
    vieja = time.time() - 400 * 86400
    os.utime(marca, (vieja, vieja))
    data, skipped = engine.scan(docs)
    assert engine.search_full(docs, "DIS206AA")["items"] and not [s for s in skipped if s["why"].startswith("abierto")]
    sim = engine.simulate(docs, "DIS206AA")
    f = next(f for fs in sim["folders"].values() for f in fs if f["file"].endswith("MDA100_L1V1R0_14-07-22.xlsx"))
    assert f["abierto"].startswith("abierto por otra persona (Luca) · la marca de LibreOffice es del ")
    assert "se puede borrar" in f["abierto"] and ".~lock.MDA100_L1V1R0_14-07-22.xlsx#" in f["abierto"]


def test_archivos_danados_y_vacios_dicen_que_les_pasa(env):
    engine, services, G, goo, docs, _ = env
    (docs / "MODULOS/MDA100/LDM-X-D1V1R3.ods").write_bytes(b"esto no es un zip")
    (docs / "MODULOS/MDA100/vacio_L1V1R0.xlsx").write_bytes(b"")
    _, skipped = engine.scan(docs)
    why = {Path(s["file"]).name: s["why"] for s in skipped}
    assert why["LDM-X-D1V1R3.ods"].startswith("no se pudo abrir: el archivo está dañado o no es realmente un .ods (BadZipFile)")
    assert why["vacio_L1V1R0.xlsx"] == "no se pudo abrir: el archivo está vacío (0 bytes)"
    assert engine.search_full(docs, "x")["skipped_note"].startswith("2 planillas NO se pudieron leer")


def test_xls_con_el_mismo_nombre_en_carpetas_distintas_no_se_pisan(tmp_path, monkeypatch):
    from app import engine
    a, b, c = tmp_path / "A" / "LDM.xls", tmp_path / "B" / "LDM.xls", tmp_path / "C" / "ldm.ods"
    for p in (a, b, c):
        p.parent.mkdir(parents=True)
        p.write_text(p.parent.name)
    llamadas = []

    def falso(cmd, **k):
        out = Path(cmd[cmd.index("--outdir") + 1])
        llamadas.append(out)
        for x in cmd[cmd.index("--outdir") + 2:]:
            (out / (Path(x).stem + ".xlsx")).write_text(Path(x).read_text())     # como LibreOffice: <nombre>.xlsx en la carpeta de salida
    monkeypatch.setattr(engine, "find_soffice", lambda: "soffice")
    monkeypatch.setattr(engine.subprocess, "run", falso)
    conv = engine.convert_to_xlsx([a, b, c], tmp_path / "out")
    assert [conv[p].read_text() for p in (a, b, c)] == ["A", "B", "C"]          # antes los tres terminaban en out/LDM.xlsx y quedaba el último
    assert len(set(llamadas)) == 3
