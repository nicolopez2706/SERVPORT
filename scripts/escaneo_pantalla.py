"""Recorre TODAS las pantallas del portal con cada rol (en un portal de prueba descartable, con datos inventados) y avisa de:
errores de JavaScript, pedidos al servidor que fallan, pantallas en blanco y textos rotos («undefined», «[object Object]», «NaN»).
No toca el portal real ni Z:/S:. Necesita Playwright (pip install playwright; playwright install chromium).
Uso (PowerShell COMÚN, en la carpeta del proyecto):  python scripts\\escaneo_pantalla.py [--capturas carpeta]"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BACK = RAIZ / "backend"
PUERTO = 8791
MALOS = re.compile(r"\bundefined\b|\[object Object\]|\bNaN\b|\bnull\b(?!a)|Traceback|Error interno")


def preparar(tmp):
    env = dict(os.environ, DATA_DIR=str(tmp / "data"), SECRET_KEY="clave-solo-para-el-escaneo-0123456789abcdef", DOCS_ROOT=str(tmp / "docs"),
               MAGNUS_PEDIDOS="", MAGNUS_SQL_CONN="", N8N_WEBHOOK_URL="")
    for v in ("MAGNUS_API_URL", "GOOGLE_CREDENCIALES", "N8N_AGENTES_URL"):
        env.pop(v, None)
    subprocess.run([sys.executable, "crear_docs_prueba.py"], cwd=BACK, env=env, capture_output=True, timeout=300)
    codigo = (
        "from app.db import connect, init_db\nfrom app.security import make_token, hash_password\nfrom app.permissions import ROLES\n"
        "init_db(); con=connect()\nout=[]\n"
        "for i,r in enumerate(ROLES):\n"
        "    e=f'rol{i}@x'\n"
        "    con.execute('INSERT OR REPLACE INTO users(email,name,role,pw_hash,must_change) VALUES(?,?,?,?,0)',(e,'Persona '+r,r,hash_password('Clave-larga-de-prueba-1')))\n"
        "    out.append(r+'|'+make_token(e))\n"
        "con.commit()\nprint('\\n'.join(out))\n")
    r = subprocess.run([sys.executable, "-c", codigo], cwd=BACK, env=env, capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise SystemExit("No se pudo preparar el portal de prueba:\n" + r.stderr[-800:])
    return env, dict(l.split("|") for l in r.stdout.strip().splitlines())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--capturas", default="")
    a = ap.parse_args(argv)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Falta Playwright (pip install playwright && playwright install chromium).")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="escaneo_pantalla_"))
    env, tokens = preparar(tmp)
    srv = subprocess.Popen([sys.executable, "tests/devserver.py", str(PUERTO)], cwd=BACK, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    hallazgos, vistas = [], 0
    try:
        time.sleep(2)
        base = f"http://127.0.0.1:{PUERTO}"
        with sync_playwright() as p:
            br = p.chromium.launch()
            for rol, tok in tokens.items():
                ctx = br.new_context(viewport={"width": 1280, "height": 900})
                pg = ctx.new_page()
                errores, fallos = [], []
                pg.on("pageerror", lambda e: errores.append(str(e)[:160]))
                pg.on("console", lambda m: errores.append("consola: " + m.text[:160]) if m.type == "error" and "Failed to load resource" not in m.text else None)
                pg.on("response", lambda r: fallos.append(f"{r.status} {r.request.method} {r.url.replace(base, '')[:90]}") if r.status >= 400 and r.status != 403 and "/api/" in r.url else None)
                pg.add_init_script(f"localStorage.setItem('sv_token','{tok}')")
                pg.goto(base + "/")
                pg.wait_for_timeout(900)
                rutas = pg.evaluate("""() => { const o = []; for (const m of Object.values(MODS)) for (const [, items] of m.nav) for (const i of items) o.push(i[0]); for (const i of ADMIN_NAV) o.push(i[0]); return o; }""")
                for ruta in rutas:
                    visible = pg.evaluate("(r) => { const all=[...Object.values(MODS).flatMap(m=>m.nav.flatMap(([,it])=>it)), ...ADMIN_NAV]; const it=all.find(i=>i[0]===r); return !it[2] || (typeof can==='function' && can(it[2])); }", ruta)
                    if not visible:
                        continue
                    errores.clear(); fallos.clear()
                    pg.goto(base + "/#/" + ruta)
                    pg.wait_for_timeout(700)
                    vistas += 1
                    texto = pg.inner_text("body")
                    if len(texto.strip()) < 40:
                        hallazgos.append(f"[{rol}] #/{ruta}: pantalla en blanco")
                    for m in MALOS.findall(texto):
                        hallazgos.append(f"[{rol}] #/{ruta}: texto roto «{m}»")
                    hallazgos += [f"[{rol}] #/{ruta}: {e}" for e in errores]
                    hallazgos += [f"[{rol}] #/{ruta}: pedido falló {f}" for f in fallos]
                    if a.capturas and rol in ("Sistemas", "Ingeniería"):
                        Path(a.capturas).mkdir(parents=True, exist_ok=True)
                        pg.screenshot(path=str(Path(a.capturas) / f"{rol}_{ruta}.png"))
                ctx.close()
            br.close()
    finally:
        srv.terminate()
    unicos = list(dict.fromkeys(hallazgos))
    print(f"Pantallas visitadas: {vistas} (todas las del menú, por cada rol). Hallazgos: {len(unicos)}")
    for h in unicos[:60]:
        print(" -", h)
    return 1 if unicos else 0


if __name__ == "__main__":
    sys.exit(main())
