"""Una carpeta es obsoleta si su NOMBRE CONTIENE «obsolet» (OBSOLETO, Obsoletos, «… codificacion OBSOLETA»): adentro todo es válido y no se limpia."""
from pathlib import Path

import pytest

from app import engine, ldm


@pytest.mark.parametrize("nombre", ["OBSOLETO", "Obsoleto", "Obsoletos", "obsoletos viejos", "RIT4H2MA - codificacion OBSOLETA", "OBSOLETA", "obs", "OBS", " Obs "])
def test_se_reconoce_la_carpeta_obsoleta(nombre):
    assert engine.es_carpeta_obsoleta(nombre) and ldm._es_obsoleto(nombre)


@pytest.mark.parametrize("nombre", ["02 - Listado de Materiales", "Topografico", "RIT4H2MA 110 50 CD L", "Documentos", "Observaciones", "obs viejas"])
def test_una_carpeta_comun_no_es_obsoleta(nombre):
    assert not engine.es_carpeta_obsoleta(nombre) and not ldm._es_obsoleto(nombre)


def test_la_limpieza_no_toca_lo_que_ya_esta_en_carpetas_obsoletas(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCS_ROOT", str(tmp_path))
    monkeypatch.setenv("EXTRA_ROOTS", "")
    base = tmp_path / "MODULOS" / "MDA300"
    # Carpeta normal con dos revisiones de la misma versión: SÍ se limpia la anterior.
    base.mkdir(parents=True)
    (base / "MDA300_L1V1R0_10-10-24.xlsx").write_bytes(b"a")
    (base / "MDA300_L1V1R1_10-10-24.xlsx").write_bytes(b"b")
    # Dentro de carpetas obsoletas (cualquier nombre que contenga «obsolet») todo vale, aunque se repitan revisiones: NO se tocan.
    for nombre in ("Obsoletos", "OBSOLETO", "MDA299 - codificacion OBSOLETA"):
        d = tmp_path / "MODULOS" / nombre
        d.mkdir(parents=True)
        (d / "X_L1V1R0_10-10-24.xlsx").write_bytes(b"a")
        (d / "X_L1V1R1_10-10-24.xlsx").write_bytes(b"b")
    moved = engine.cleanup_folders(tmp_path, dry_run=True)
    assert [m["file"].replace("\\", "/").split("/")[-1] for m in moved] == ["MDA300_L1V1R0_10-10-24.xlsx"], moved


def test_el_recorrido_de_listas_no_entra_a_carpetas_obsoletas(tmp_path):
    prod = tmp_path / "RIT4H2MA 110 50 CD L"
    (prod / "02 - Listado de Materiales").mkdir(parents=True)
    (prod / "02 - Listado de Materiales" / "RIT4H2MA_L1V1R3_24-04-2025.ods").write_bytes(b"x")
    (prod / "Obsoletos").mkdir()
    (prod / "Obsoletos" / "RIT4H2MA_L1V1R1.ods").write_bytes(b"x")
    (prod / "RIT4H2MA - codificacion OBSOLETA").mkdir()
    (prod / "RIT4H2MA - codificacion OBSOLETA" / "RIT4H2MA_L1V1R0.ods").write_bytes(b"x")
    nombres = sorted(p.name for p, _ in ldm._recorrer(prod))
    assert nombres == ["RIT4H2MA_L1V1R3_24-04-2025.ods"]
