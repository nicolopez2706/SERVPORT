import json
import sys
from pathlib import Path

BACK = Path(__file__).resolve().parent.parent


def _correr(monkeypatch, capsys, *args):
    sys.path.insert(0, str(BACK))
    try:
        import cargar_tareas_administracion as M
        monkeypatch.setattr(sys, "argv", ["x", *args])
        M.main()
    finally:
        sys.path.remove(str(BACK))
    return capsys.readouterr().out


def _base():
    from app import db
    from app.security import hash_password
    db.init_db()
    con = db.connect()
    for e, n, r in [("sis@x", "Nicolas Lopez", "Sistemas"), ("ger@x", "Priscila Delfino", "Gerencia"),
                    ("adm@x", "Julieta Luna", "Administración"), ("ing@x", "Luca Bazzoli", "Ingeniería")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, r, hash_password("clave1234")))
    con.commit(); con.close()
    return db


def test_el_catalogo_trae_grupos_y_tareas_validos():
    cat = json.loads((BACK / "catalogos" / "administracion_catalogo.json").read_text(encoding="utf-8"))
    assert len(cat["grupos"]) == 8
    titulos = [(g["nombre"], t["titulo"]) for g in cat["grupos"] for t in g["tareas"]]
    assert len(titulos) == len(set(titulos)) and len(titulos) > 40
    assert all(t["dia"] is None or 1 <= t["dia"] <= 31 for g in cat["grupos"] for t in g["tareas"])


def test_carga_es_idempotente_y_respeta_responsables(monkeypatch, capsys):
    db = _base()
    out = _correr(monkeypatch, capsys, "--simular")
    assert "SIMULACIÓN" in out
    con = db.connect()
    assert con.execute("SELECT COUNT(*) FROM cr_grupos").fetchone()[0] == 0   # simular no guarda nada
    con.close()

    _correr(monkeypatch, capsys)
    con = db.connect()
    assert con.execute("SELECT COUNT(*) FROM cr_grupos WHERE area='administracion'").fetchone()[0] == 8
    n = con.execute("SELECT COUNT(*) FROM cr_plantillas WHERE tipo='mensual' AND activa=1").fetchone()[0]
    assert n > 40
    # Nico (Sistemas) y Julia existen: son miembros y tienen sus tareas; Priscila lidera Comercio exterior
    r = con.execute("SELECT responsable FROM cr_plantillas WHERE titulo LIKE 'Cruce de compras%'").fetchone()
    assert r["responsable"] == "sis@x"
    r = con.execute("SELECT responsable FROM cr_plantillas WHERE titulo='Boletas UOM'").fetchone()
    assert r["responsable"] == "adm@x"
    lid = con.execute("SELECT m.email FROM cr_miembros m JOIN cr_grupos g ON g.id=m.grupo_id WHERE g.nombre='Comercio exterior' AND m.lider=1").fetchone()
    assert lid["email"] == "ger@x"
    # quien no tiene usuario: la tarea queda sin responsable y el nombre previsto en la descripción
    r = con.execute("SELECT responsable,descripcion FROM cr_plantillas WHERE titulo='Cierre del libro IVA compras'").fetchone()
    assert r["responsable"] is None and "Nicolás Rossi" in r["descripcion"]
    # la tarea del mes en curso se creó (hay copias en el proyecto del mes)
    assert con.execute("SELECT COUNT(*) FROM cr_tareas").fetchone()[0] == n
    # el día fijo se tradujo a vencimiento
    assert con.execute("SELECT vence FROM cr_tareas WHERE titulo LIKE 'Cruce de compras%'").fetchone()["vence"].endswith("-14")
    con.close()

    _correr(monkeypatch, capsys)                                              # segunda vez: no duplica nada
    con = db.connect()
    assert con.execute("SELECT COUNT(*) FROM cr_grupos").fetchone()[0] == 8
    assert con.execute("SELECT COUNT(*) FROM cr_plantillas WHERE tipo='mensual' AND activa=1").fetchone()[0] == n
    con.close()
