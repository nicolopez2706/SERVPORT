"""Carga en Cronos los grupos de Administración y sus «Tareas del mes» desde un catálogo (archivo JSON).

El catálogo está en backend\\catalogos\\administracion_catalogo.json (borrador: nombres del equipo y tareas, sin importes ni claves).
Se puede indicar otro con --catalogo.

Uso (desde la carpeta backend, con el entorno virtual):
    .\\.venv\\Scripts\\python.exe cargar_tareas_administracion.py --simular     muestra qué haría, sin tocar nada
    .\\.venv\\Scripts\\python.exe cargar_tareas_administracion.py               carga de verdad

Qué hace:
  * Crea cada grupo de Administración que no exista (si ya existe uno con el mismo nombre, lo usa).
  * Suma como miembros (y líder) a las personas del catálogo QUE YA TIENEN USUARIO en este portal. Se buscan por
    nombre, sin importar tildes ni mayúsculas. No crea usuarios ni claves: las personas que falten se ven en el informe final.
  * Carga cada tarea como «se repite todos los meses», desde el mes en curso. Si el responsable todavía no es miembro del
    grupo (porque no tiene usuario), la tarea queda SIN responsable y el nombre previsto queda escrito en su descripción.
  * Se puede correr varias veces: no repite grupos, miembros ni tareas que ya existen. Si después se crea el usuario de
    alguien que faltaba, correrlo de nuevo lo suma al grupo, pero las tareas ya cargadas no se reasignan solas: el responsable
    se elige desde el portal (Tareas del mes → la tarea → responsable).
No cambia ni borra nada que ya exista."""
import argparse
import json
import sys
import unicodedata
from pathlib import Path

from app import cronos as C
from app import cronos_fijas as F
from app.db import connect, init_db


def _n(s):
    """Texto comparable: sin tildes, en minúsculas y con espacios simples."""
    s = unicodedata.normalize("NFKD", str(s or ""))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def _usuarios():
    con = connect()
    try:
        return [dict(r) for r in con.execute("SELECT email,name,role,active FROM users WHERE active=1")]
    finally:
        con.close()


def _buscar(usuarios, nombre, alias=None):
    """(usuario o None, motivo). Solo sirve si hay UNA persona activa con ese nombre (o con uno de sus alias del catálogo)."""
    if not nombre:
        return None, ""
    nombres = {_n(nombre)} | {_n(x) for x in (alias or {}).get(nombre, [])}
    hay = [u for u in usuarios if _n(u["name"]) in nombres]
    if len(hay) == 1:
        return hay[0], ""
    if not hay:
        return None, "sin usuario"
    return None, "más de un usuario con ese nombre"


def _quien_corre(correo):
    con = connect()
    try:
        if correo:
            r = con.execute("SELECT * FROM users WHERE email=? AND active=1", (correo.strip().lower(),)).fetchone()
        else:
            r = None
            for e in con.execute("SELECT * FROM users WHERE active=1 ORDER BY email").fetchall():
                if C.es_admin(dict(e)):
                    r = e
                    if e["role"] == "Sistemas":
                        break
        if not r:
            raise SystemExit("No encontré un usuario de Gerencia o Sistemas para cargar. Indicá uno con --usuario correo.")
        from app.services import user_public
        u = user_public(r)
    finally:
        con.close()
    if not C.es_admin(u):
        raise SystemExit("Quien carga tiene que ser de Gerencia o Sistemas (así puede crear grupos y tareas en cualquier grupo).")
    return u


def _grupo_id(nombre):
    con = connect()
    try:
        r = con.execute("SELECT id,area,archivado FROM cr_grupos WHERE nombre=? COLLATE NOCASE", (nombre,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def _miembros(gid):
    con = connect()
    try:
        return {r["email"]: bool(r["lider"]) for r in con.execute("SELECT email,lider FROM cr_miembros WHERE grupo_id=?", (gid,))}
    finally:
        con.close()


def _titulos_existentes(gid):
    con = connect()
    try:
        return {_n(r["titulo"]) for r in con.execute(
            "SELECT titulo FROM cr_plantillas WHERE grupo_id=? AND tipo='mensual' AND activa=1", (gid,))}
    finally:
        con.close()


def _descripcion(t, resp_nombre, resp_ok):
    partes = [f"Cuándo: {t['cuando']}."] if t.get("cuando") else []
    if t.get("involucrados"):
        partes.append(f"Involucrados: {t['involucrados']}.")
    if resp_nombre and not resp_ok:
        partes.append(f"Responsable previsto: {resp_nombre} (todavía no figura como miembro del grupo en este portal).")
    if t.get("nota"):
        partes.append(t["nota"])
    partes.append("Tarea cargada como borrador desde el relevamiento de la carpeta de Administración; falta validarla.")
    return " ".join(partes)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--catalogo", help="Ruta del catálogo JSON (por defecto: catalogos\\administracion_catalogo.json)")
    ap.add_argument("--usuario", help="Correo de quien carga (Gerencia o Sistemas). Por defecto, el primer usuario de Sistemas.")
    ap.add_argument("--simular", action="store_true", help="Solo mostrar qué se haría, sin guardar nada.")
    a = ap.parse_args()

    ruta = Path(a.catalogo) if a.catalogo else Path(__file__).resolve().parent / "catalogos" / "administracion_catalogo.json"
    if not ruta.exists():
        raise SystemExit(f"No encuentro el catálogo: {ruta}\nHacé git pull o indicá otra ruta con --catalogo.")
    cat = json.loads(ruta.read_text(encoding="utf-8"))

    init_db()
    usuarios = _usuarios()
    u = _quien_corre(a.usuario)
    simular = a.simular
    print(("SIMULACIÓN (no se guarda nada). " if simular else "") + f"Carga hecha como: {u['name']} ({u['role']})\n")

    sin_usuario, creados_g, creadas_t, ya_t, sin_resp = set(), 0, 0, 0, 0
    for g in cat["grupos"]:
        existente = _grupo_id(g["nombre"])
        if existente and existente["area"] != "administracion":
            print(f"[{g['nombre']}] ya existe pero es de otra área: se saltea.")
            continue
        if existente and existente["archivado"]:
            print(f"[{g['nombre']}] existe pero está archivado: se saltea.")
            continue
        if existente:
            gid = existente["id"]
            print(f"[{g['nombre']}] ya existía: se usa.")
        elif simular:
            gid = None
            print(f"[{g['nombre']}] se crearía.")
        else:
            gid = C.crear_grupo(u, g["nombre"], g.get("descripcion", ""), "administracion")["id"]
            creados_g += 1
            print(f"[{g['nombre']}] creado.")

        # miembros y líder (solo quienes ya tienen usuario)
        quienes = [(n, False) for n in g.get("miembros", [])]
        if g.get("lider"):
            quienes.insert(0, (g["lider"], True))
        miembros = _miembros(gid) if gid else {}
        en_grupo = {}
        for nombre, lider in quienes:
            us, motivo = _buscar(usuarios, nombre, cat.get("alias"))
            if not us:
                sin_usuario.add(f"{nombre} ({motivo})")
                continue
            en_grupo[_n(nombre)] = us["email"]
            ya = miembros.get(us["email"])
            if ya is not None and (ya or not lider):
                continue
            if simular or gid is None:
                print(f"    sumaría a {us['name']}" + (" como líder" if lider else ""))
                continue
            try:
                C.agregar_miembro(u, gid, us["email"], lider)
                miembros[us["email"]] = lider
                print(f"    suma a {us['name']}" + (" como líder" if lider else ""))
            except ValueError as e:
                print(f"    {us['name']}: {e}")

        # tareas del mes
        existentes = _titulos_existentes(gid) if gid else set()
        orden = 0
        for t in g["tareas"]:
            orden += 10
            if _n(t["titulo"]) in existentes:
                ya_t += 1
                continue
            resp_email = en_grupo.get(_n(t.get("responsable")))
            if t.get("responsable") and not resp_email:
                sin_resp += 1
            datos = {"titulo": t["titulo"], "descripcion": _descripcion(t, t.get("responsable"), bool(resp_email)),
                     "responsable": resp_email, "dia": t.get("dia"), "orden": orden}
            if simular or gid is None:
                creadas_t += 1
                continue
            try:
                F.crear_fija(u, gid, "mensual", datos, "si", F.mes_actual())
                creadas_t += 1
            except ValueError as e:
                print(f"    No se pudo cargar «{t['titulo']}»: {e}")
        print(f"    tareas del mes: {len(g['tareas'])} en el catálogo")

    print("\n--- Resumen ---")
    print(f"Grupos creados: {creados_g}")
    print(f"Tareas {'que se cargarían' if simular else 'cargadas'}: {creadas_t}   (ya estaban: {ya_t})")
    print(f"Tareas que quedan sin responsable porque la persona no tiene usuario o no es miembro: {sin_resp}")
    if sin_usuario:
        print("Personas del catálogo que no encontré como usuarios del portal (hay que crearles el usuario y volver a correr esto):")
        for s in sorted(sin_usuario):
            print(f"   - {s}")
    omit = cat.get("omitidas") or []
    if omit:
        print("\nNo se cargaron como tareas del mes (por frecuencia semanal/diaria, anual, eventual o dudosa):")
        for o in omit:
            print(f"   - {o}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
