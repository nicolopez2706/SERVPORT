"""Borrado de datos: solo Sistemas, siempre con el PIN propio de cada persona. Todo en carpetas temporales (nunca backend/data real)."""
import pytest

from app.permissions import PermissionDenied


@pytest.fixture()
def b(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCS_ROOT", str(tmp_path / "docs"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "docs").mkdir()
    from app import borrado, db, services
    from app.security import hash_password
    db.init_db()
    con = db.connect()
    for e, n, rol in [("sis1@x", "Nico", "Sistemas"), ("sis2@x", "Diana", "Sistemas"), ("ing@x", "Luca", "Ingeniería"), ("ger@x", "Priscila", "Gerencia")]:
        con.execute("INSERT INTO users(email,name,role,pw_hash) VALUES(?,?,?,?)", (e, n, rol, hash_password("clave1234")))
    # pedidos de prueba con su historial y respaldos
    for i, st in enumerate(["completado", "falló", "rechazado", "ejecutando"], start=1):
        con.execute("INSERT INTO orders(id,type,status,params,created_by,created_at) VALUES(?,?,?,?,?,?)",
                    (i, "codigo", st, '{"from":"A","to":"B"}', "prueba@x" if i < 3 else "ing@x", f"2026-12-0{i}T10:00:00"))
        con.execute("INSERT INTO events(order_id,at,by,text) VALUES(?,?,?,?)", (i, "2026-12-01T10:00:00", "x", "evento"))
        con.execute("INSERT INTO audit(at,by,action,target,detail) VALUES(?,?,?,?,?)", (f"2026-12-0{i}T10:00:00", "x", "Creó pedido", f"#{i}", ""))
        carpeta = tmp_path / "data" / "respaldos" / f"pedido_{i}"
        carpeta.mkdir(parents=True)
        (carpeta / "a.xlsx").write_bytes(b"x" * 100)
    con.execute("INSERT INTO audit(at,by,action,target,detail) VALUES('2026-12-09T10:00:00','sis1@x','Cambió su clave','','')")
    con.commit()
    con.close()
    users = {k: services.get_user(k) for k in ("sis1@x", "sis2@x", "ing@x", "ger@x")}
    return borrado, users, tmp_path


def contar(tabla, where="1=1", params=()):
    from app import db
    con = db.connect()
    try:
        return con.execute(f"SELECT COUNT(*) FROM {tabla} WHERE {where}", params).fetchone()[0]
    finally:
        con.close()


def crear_pin(b_, u, pin="123456"):
    b_.poner_pin(u, pin, password="clave1234")


def test_solo_sistemas_ve_y_borra(b):
    borrado, u, _ = b
    for k in ("ing@x", "ger@x"):
        with pytest.raises(PermissionDenied):
            borrado.estado(u[k])
        with pytest.raises(PermissionDenied):
            borrado.vista(u[k], "pedidos", {})
        with pytest.raises(PermissionDenied):
            borrado.borrar(u[k], "pedidos", {}, "123456", 1, "clave1234")
        with pytest.raises(PermissionDenied):
            borrado.poner_pin(u[k], "123456", password="clave1234")
    assert borrado.estado(u["sis1@x"])["pin"]["tiene"] is False


def test_pin_formato_y_clave_para_crearlo(b):
    borrado, u, _ = b
    for malo in ("12345", "abcdef", "12 3456", "12345678901", ""):
        with pytest.raises(ValueError):
            borrado.poner_pin(u["sis1@x"], malo, password="clave1234")
    with pytest.raises(ValueError):                                   # sin la clave de ingreso no se crea
        borrado.poner_pin(u["sis1@x"], "123456", password="otra")
    crear_pin(borrado, u["sis1@x"])
    assert borrado.estado(u["sis1@x"])["pin"]["tiene"] is True
    from app import db
    con = db.connect()
    h = con.execute("SELECT pin_hash FROM borrado_pin WHERE email='sis1@x'").fetchone()[0]
    con.close()
    assert "123456" not in h and h.startswith("scrypt$")


def test_cambiar_pin_pide_el_actual_o_la_clave(b):
    borrado, u, _ = b
    crear_pin(borrado, u["sis1@x"], "123456")
    with pytest.raises(PermissionDenied):
        borrado.poner_pin(u["sis1@x"], "654321", pin_actual="000000")
    borrado.poner_pin(u["sis1@x"], "654321", pin_actual="123456")
    with pytest.raises(ValueError):
        borrado.poner_pin(u["sis1@x"], "654321", pin_actual="654321")      # igual al actual
    borrado.poner_pin(u["sis1@x"], "111111", password="clave1234")          # lo olvidó: usa la clave
    assert borrado.borrar(u["sis1@x"], "auditoria", {"texto": "clave"}, "111111", 1, "clave1234")["borrados"] == 1


def test_borrar_pide_pin_y_clave(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    with pytest.raises(ValueError):                                   # sin PIN creado
        borrado.borrar(s, "pedidos", {"ids": "3"}, "123456", 1, "clave1234")
    crear_pin(borrado, s)
    with pytest.raises(ValueError):
        borrado.borrar(s, "pedidos", {"ids": "3"}, "123456", 1, "")                  # falta la clave
    with pytest.raises(PermissionDenied) as e:
        borrado.borrar(s, "pedidos", {"ids": "3"}, "123456", 1, "otra-clave")        # clave de SERVPORT equivocada
    assert "clave" in str(e.value).lower()
    with pytest.raises(PermissionDenied):
        borrado.borrar(s, "pedidos", {"ids": "3"}, "999999", 1, "clave1234")
    with pytest.raises(PermissionDenied):
        borrado.borrar(s, "pedidos", {"ids": "3"}, "", 1, "clave1234")
    assert contar("orders", "id=3") == 1                               # nada se borró
    assert contar("borrado_registro", "accion LIKE 'PIN incorrecto%'") == 3         # la clave equivocada también cuenta como intento


def test_cada_persona_tiene_su_pin(b):
    borrado, u, _ = b
    crear_pin(borrado, u["sis1@x"], "123456")
    crear_pin(borrado, u["sis2@x"], "777777")
    with pytest.raises(PermissionDenied):                              # el PIN de otra persona no sirve
        borrado.borrar(u["sis2@x"], "pedidos", {"ids": "3"}, "123456", 1, "clave1234")
    assert borrado.borrar(u["sis2@x"], "pedidos", {"ids": "3"}, "777777", 1, "clave1234")["borrados"] == 1


def test_bloqueo_tras_cinco_intentos(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    for i in range(4):
        with pytest.raises(PermissionDenied) as e:
            borrado.borrar(s, "pedidos", {"ids": "3"}, "000000", 1, "clave1234")
        assert "intentos" in str(e.value)
    with pytest.raises(PermissionDenied) as e:
        borrado.borrar(s, "pedidos", {"ids": "3"}, "000000", 1, "clave1234")
    assert "bloque" in str(e.value)
    with pytest.raises(PermissionDenied) as e:                          # ahora ni el PIN correcto sirve
        borrado.borrar(s, "pedidos", {"ids": "3"}, "123456", 1, "clave1234")
    assert "bloqueado" in str(e.value)
    assert borrado.estado(s)["pin"]["bloqueado_min"] > 0
    assert contar("orders", "id=3") == 1
    assert contar("borrado_registro", "accion LIKE 'PIN incorrecto%'") == 5       # cada intento quedó anotado
    from app import db
    con = db.connect()                                                   # pasado el tiempo, vuelve a funcionar
    con.execute("UPDATE borrado_pin SET bloqueado_hasta='2000-01-01T00:00:00'")
    con.commit()
    con.close()
    assert borrado.borrar(s, "pedidos", {"ids": "3"}, "123456", 1, "clave1234")["borrados"] == 1


def test_pin_correcto_reinicia_los_fallos(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    for _ in range(3):
        with pytest.raises(PermissionDenied):
            borrado.borrar(s, "pedidos", {"ids": "3"}, "000000", 1, "clave1234")
    borrado.borrar(s, "pedidos", {"ids": "3"}, "123456", 1, "clave1234")
    for _ in range(4):                                                  # empieza de cero: no se bloquea con 4 más
        with pytest.raises(PermissionDenied):
            borrado.borrar(s, "pedidos", {"ids": "1"}, "000000", 1, "clave1234")
    assert borrado.estado(s)["pin"]["bloqueado_min"] == 0


def test_vista_no_borra_y_cuenta(b):
    borrado, u, _ = b
    v = borrado.vista(u["sis1@x"], "pedidos", {"persona": "prueba"})
    assert v["total"] == 2 and {m["id"] for m in v["muestra"]} == {1, 2}
    assert any("REVERTIR" in a for a in v["advertencias"])               # el 1 está completado: avisa que no se podrá revertir
    assert v["bytes"] == 200
    assert contar("orders") == 4
    sin = borrado.vista(u["sis1@x"], "pedidos", {})
    assert sin["total"] == 3 and any("ejecutando" in a or "se están aplicando" in a for a in sin["advertencias"])   # el #4 no se toca
    assert any("TODO" in a for a in sin["advertencias"])


def test_borrar_pedidos_con_eventos_respaldos_y_auditoria_opcional(b):
    borrado, u, tmp = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    r = borrado.borrar(s, "pedidos", {"ids": "1, 2"}, "123456", 2, "clave1234")
    assert r["borrados"] == 2
    assert contar("orders") == 2 and contar("events", "order_id IN (1,2)") == 0 and contar("events") == 2
    assert not (tmp / "data" / "respaldos" / "pedido_1").exists() and not (tmp / "data" / "respaldos" / "pedido_2").exists()
    assert (tmp / "data" / "respaldos" / "pedido_3").exists()
    assert contar("audit", "target IN ('#1','#2')") == 2                  # la auditoría se queda salvo que se pida
    r = borrado.borrar(s, "pedidos", {"ids": "3", "con_auditoria": True}, "123456", 1, "clave1234")
    assert r["auditoria_extra"] == 1 and contar("audit", "target='#3'") == 0 and contar("audit", "target='#4'") == 1


def test_pedido_ejecutando_nunca_se_borra(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    with pytest.raises(ValueError):
        borrado.borrar(s, "pedidos", {"ids": "4"}, "123456", 0, "clave1234")
    assert contar("orders", "id=4") == 1


def test_la_cantidad_tiene_que_coincidir_con_la_vista(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    with pytest.raises(ValueError) as e:
        borrado.borrar(s, "pedidos", {"persona": "prueba"}, "123456", 5, "clave1234")
    assert "cambió" in str(e.value)
    assert contar("orders") == 4


def test_auditoria_con_filtros(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    assert borrado.vista(s, "auditoria", {"desde": "2026-12-02", "hasta": "2026-12-03"})["total"] == 2
    assert borrado.vista(s, "auditoria", {"persona": "sis1"})["total"] == 1
    assert borrado.vista(s, "auditoria", {"texto": "Creó"})["total"] == 4
    borrado.borrar(s, "auditoria", {"desde": "2026-12-02", "hasta": "2026-12-03"}, "123456", 2, "clave1234")
    assert contar("audit", "substr(at,1,10) IN ('2026-12-02','2026-12-03')") == 0
    assert contar("audit", "substr(at,1,10)='2026-12-01'") == 1
    with pytest.raises(ValueError):
        borrado.vista(s, "auditoria", {"desde": "ayer"})
    with pytest.raises(ValueError):
        borrado.vista(s, "auditoria", {"ids": "uno"})


def test_otras_categorias(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    from app import db
    con = db.connect()
    con.execute("INSERT INTO requests(what,by,at) VALUES('falta X','ing@x','2026-12-05T09:00:00')")
    con.execute("INSERT INTO derivaciones(area,via,de_email,mensaje,creado) VALUES('Ingeniería','mail','ing@x','hola','2026-12-05T09:00:00')")
    con.execute("INSERT INTO lexa_memoria(email,texto,creado) VALUES('ing@x','le gusta X','2026-12-05T09:00:00')")
    con.execute("INSERT INTO produccion_envios(interno,numero,estado,registrado) VALUES(7,'P7','enviado','2026-12-05T09:00:00')")
    con.execute("INSERT INTO cr_auditoria(en,por,accion,entidad) VALUES('2026-12-05T09:00:00','x','editó','tarea')")
    con.commit()
    con.close()
    for cat, tabla in [("solicitudes", "requests"), ("derivaciones", "derivaciones"), ("lexa_memoria", "lexa_memoria"),
                       ("avisos_produccion", "produccion_envios"), ("auditoria_cronos", "cr_auditoria")]:
        assert borrado.vista(s, cat, {})["total"] == 1
        assert borrado.borrar(s, cat, {}, "123456", 1, "clave1234")["borrados"] == 1
        assert contar(tabla) == 0
    with pytest.raises(ValueError):
        borrado.vista(s, "usuarios", {})                                  # los usuarios NO se pueden borrar por acá
    assert contar("users") == 4


def test_constancia_del_borrado_no_se_borra_y_no_guarda_contenido(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    borrado.borrar(s, "pedidos", {"ids": "1"}, "123456", 1, "clave1234")
    reg = borrado.registro(s)
    mio = [r for r in reg if r["accion"] == "Borró"][0]
    assert mio["by"] == "sis1@x" and mio["categoria"] == "pedidos" and mio["cantidad"] == 1 and '"ids": [1]' in mio["filtros"]
    assert "PIN creado" in [r["accion"] for r in reg]
    with pytest.raises(ValueError):                                     # no existe categoría para borrar la constancia
        borrado.vista(s, "borrado_registro", {})
    # ni siquiera borrando toda la auditoría se toca la constancia
    borrado.borrar(s, "auditoria", {}, "123456", borrado.vista(s, "auditoria", {})["total"], "clave1234")
    assert contar("borrado_registro", "accion='Borró'") == 2


def test_rutas_http(b):
    from app import router
    from app.security import make_token
    borrado, u, _ = b
    sis, ing = make_token("sis1@x"), make_token("ing@x")
    assert "borrado" in router._perms(u["sis1@x"]) and "borrado" not in router._perms(u["ing@x"])
    assert router.dispatch("GET", "/api/borrado", {}, {}, ing)[0] == 403
    assert router.dispatch("POST", "/api/borrado/vista", {}, {"categoria": "pedidos"}, ing)[0] == 403
    assert router.dispatch("GET", "/api/borrado", {}, {}, sis)[0] == 200
    assert router.dispatch("POST", "/api/borrado/pin", {}, {"pin": "123456", "password": "clave1234"}, sis)[0] == 200
    cod, v = router.dispatch("POST", "/api/borrado/vista", {}, {"categoria": "pedidos", "filtros": {"ids": "3"}}, sis)
    assert cod == 200 and v["total"] == 1
    assert router.dispatch("POST", "/api/borrado/ejecutar", {}, {"categoria": "pedidos", "filtros": {"ids": "3"}, "pin": "0", "esperado": 1, "password": "clave1234"}, sis)[0] == 403
    cod, r = router.dispatch("POST", "/api/borrado/ejecutar", {}, {"categoria": "pedidos", "filtros": {"ids": "3"}, "pin": "123456", "esperado": 1, "password": "clave1234"}, sis)
    assert cod == 200 and r["borrados"] == 1
    assert router.dispatch("GET", "/api/borrado/registro", {}, {}, ing)[0] == 403


def test_estado_inexistente_avisa_y_cualquier_estado_se_borra(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    v = borrado.vista(s, "pedidos", {"estado": "pruebas"})
    assert v["total"] == 0 and any("Ningún registro tiene el estado" in a for a in v["advertencias"])
    assert borrado.vista(s, "pedidos", {"ids": "1, 2, 3, 4"})["total"] == 3          # completado, falló y rechazado entran sin importar el estado


def test_mantener_borra_todo_menos_lo_que_se_mantiene(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    v = borrado.vista(s, "pedidos", {"mantener_ids": "1, 3"})
    assert v["total"] == 1 and v["muestra"][0]["id"] == 2                  # 1 y 3 se mantienen, el 4 se está aplicando
    assert any("mantener" in a for a in v["advertencias"])
    assert borrado.vista(s, "pedidos", {"persona": "prueba", "mantener_estado": "falló"})["total"] == 1     # borra los de prueba salvo el que falló
    r = borrado.borrar(s, "pedidos", {"mantener_ids": [1, 3]}, "123456", 1, "clave1234")
    assert r["borrados"] == 1 and {x for x in range(1, 5) if contar("orders", "id=?", (x,))} == {1, 3, 4}
    assert (b[2] / "data" / "respaldos" / "pedido_1").exists() and not (b[2] / "data" / "respaldos" / "pedido_2").exists()
    # auditoría: borrar todo salvo lo de una persona
    assert borrado.vista(s, "auditoria", {"mantener_persona": "sis1"})["total"] == contar("audit") - 1
    with pytest.raises(ValueError):
        borrado.vista(s, "auditoria", {"mantener_desde": "ayer"})


def test_tiempos_de_cronos(b):
    borrado, u, _ = b
    s = u["sis1@x"]
    crear_pin(borrado, s)
    from app import db
    con = db.connect()
    con.execute("INSERT INTO cr_grupos(nombre,descripcion,creado_por,creado_en) VALUES('G','','x','2026-12-01T00:00:00')")
    con.execute("INSERT INTO cr_proyectos(grupo_id,nombre,creado_por,creado_en,actualizado_en) VALUES(1,'P','x','2026-12-01T00:00:00','2026-12-01T00:00:00')")
    con.execute("INSERT INTO cr_tareas(proyecto_id,titulo,creado_por,creado_en,actualizado_en) VALUES(1,'T','x','2026-12-01','2026-12-01')")
    for i, (em, ini, fin) in enumerate([("a@x", "2026-12-01T09:00:00", "2026-12-01T10:00:00"), ("b@x", "2026-12-02T09:00:00", "2026-12-02T11:00:00"), ("c@x", "2026-12-03T09:00:00", None)]):
        con.execute("INSERT INTO cr_registros(tarea_id,email,inicio,fin,creado_en) VALUES(1,?,?,?,?)", (em, ini, fin, ini))
    con.commit()
    con.close()
    v = borrado.vista(s, "tiempos_cronos", {})
    assert v["total"] == 3 and any("corriendo" in a for a in v["advertencias"])
    assert borrado.vista(s, "tiempos_cronos", {"persona": "b@x"})["total"] == 1
    r = borrado.borrar(s, "tiempos_cronos", {"mantener_persona": "a@x"}, "123456", 2, "clave1234")
    assert r["borrados"] == 2 and contar("cr_registros") == 1 and contar("cr_tareas") == 1 and contar("cr_proyectos") == 1     # tareas y proyectos quedan
