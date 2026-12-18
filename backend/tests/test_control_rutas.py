"""Control riguroso de rutas: todas las rutas, con cada rol y con datos basura.
Reglas: sin sesión siempre 401 (salvo las públicas); ninguna combinación puede dar error interno (500);
y lo que lee Magnus o arma equipos exige el rol correcto."""
import re

import pytest

from test_core import env  # noqa: F401
from app import router
from app.db import connect
from app.security import hash_password, make_token

ROLES = ["Ingeniería", "Abastecimiento", "Gerencia", "Sistemas", "Administración", "Colaborador", "Automatización"]

BASURA = [
    {}, {"x": None},
    {k: v for k in ("nombre", "titulo", "descripcion", "email", "para", "tipo", "motivo", "codigo", "estado", "area", "vence",
                    "inicio", "fin", "valor", "desde", "hasta", "prioridad", "responsable", "mes", "repetir", "origen", "role",
                    "password", "current", "new", "code", "desc", "kind", "what", "comment", "note", "familia")
     for v in ["'; DROP TABLE users;--"]},
    {k: 10 ** 30 for k in ("grupo_id", "proyecto_id", "tarea_id", "cantidad", "estimado_h", "dia", "tarifa", "valor", "id")},
    {k: [1, {"a": 2}] for k in ("nombre", "titulo", "email", "para", "tipo", "codigo", "valores", "alts", "folders", "params")},
    {k: {"a": 1} for k in ("nombre", "titulo", "email", "tipo", "fin", "inicio", "vence", "responsable")},
    {k: "x" * 20000 for k in ("nombre", "titulo", "descripcion", "motivo", "nota", "email", "codigo")},
    {k: -1 for k in ("grupo_id", "proyecto_id", "cantidad", "estimado_h", "dia", "valor")},
    {k: True for k in ("grupo_id", "simular", "lider", "activo", "dry_run")},
    {"fin": "2026-13-45", "inicio": "no es fecha", "vence": "31/02/2026", "desde": "x", "hasta": "x", "mes": "2026-99"},
]


def _ruta(patron):
    return re.sub(r"\(\[\^/\]\+\)", "1", re.sub(r"\(\\d\+\)", "1", patron))


@pytest.fixture()
def sesiones(env):
    services, u, docs, data = env
    con = connect()
    tokens = {}
    for i, rol in enumerate(ROLES):
        em = f"rol{i}@x"
        con.execute("INSERT OR REPLACE INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (em, rol, rol, hash_password("clave1234")))
        tokens[rol] = make_token(em)
    con.commit()
    con.close()
    # un grupo con proyecto y tarea para que los ids "1" existan
    from app import cronos
    sis = services.get_user("rol3@x")
    g = cronos.crear_grupo(sis, "Prueba", "", "ingenieria")["id"]
    p = cronos.crear_proyecto(sis, g, "Proyecto de prueba")["id"]
    cronos.crear_tarea(sis, p, "Tarea de prueba")
    return tokens


def test_sin_sesion_siempre_401(env):
    for meth, pat, _ in router.ROUTES:
        path = _ruta(pat)
        if (meth, path) in router.PUBLIC:
            continue
        st, _r = router.dispatch(meth, path, {}, {}, None)
        assert st == 401, (meth, path, st)
        st, _r = router.dispatch(meth, path, {}, {}, "token-falso")
        assert st == 401, (meth, path, st)


def test_ninguna_ruta_da_error_interno(sesiones):
    malas = []
    for meth, pat, _ in router.ROUTES:
        path = _ruta(pat)
        if (meth, path) in router.PUBLIC or "/export" in path or "exportar" in path:
            continue
        for rol, tok in sesiones.items():
            for b in BASURA:
                q = {k: str(v) for k, v in b.items() if not isinstance(v, (dict, list))} if meth == "GET" else {}
                st, r = router.dispatch(meth, path, q, b if meth != "GET" else {}, tok)
                if st >= 500:
                    malas.append((meth, path, rol, st, str(r)[:120]))
    assert not malas, "\n".join(map(str, malas[:15]))


# quién puede qué en lo nuevo de Magnus (rol → permitido)
MAGNUS = {"Ingeniería": True, "Gerencia": True, "Sistemas": True, "Automatización": True,
          "Abastecimiento": False, "Administración": False, "Colaborador": False}


@pytest.mark.parametrize("ruta", [("GET", "/api/crono/magnus"), ("POST", "/api/crono/magnus/sincronizar")])
def test_magnus_solo_roles_permitidos(sesiones, ruta):
    meth, path = ruta
    for rol, ok in MAGNUS.items():
        st, r = router.dispatch(meth, path, {}, {"simular": True} if meth == "POST" else {}, sesiones[rol])
        if ok:
            assert st != 403, (rol, st, r)
        else:
            assert st == 403, (rol, st, r)
