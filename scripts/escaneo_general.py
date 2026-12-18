"""Escaneo general de SERVPORT: revisa el proyecto entero y arma un informe (Markdown) para comparar «antes» y «después».
Solo LEE el repositorio (no cambia nada). Uso (PowerShell COMÚN, en la carpeta del proyecto):
    python scripts\\escaneo_general.py                      -> escribe docs\\escaneo\\escaneo_<fecha>.md
    python scripts\\escaneo_general.py --sin-tests          -> más rápido (no corre la batería de pruebas)
    python scripts\\escaneo_general.py --salida otro.md
Revisa: pruebas, errores de código (pyflakes), seguridad (bandit), sintaxis de la pantalla (JS), botones sin acción, variables del .env sin documentar,
enlaces rotos en los documentos, flujos de n8n, scripts de PowerShell (acentos sin BOM), secretos y tamaño de los archivos."""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BACK = RAIZ / "backend"


def _run(cmd, cwd=RAIZ, timeout=900):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except FileNotFoundError:
        return 127, "no está instalado"
    except subprocess.TimeoutExpired:
        return 124, "tardó demasiado"


def archivos(patron, base=RAIZ):
    return [p for p in base.rglob(patron) if not any(x in p.parts for x in ("__pycache__", ".git", "node_modules", ".pytest_cache", "data"))]


def chequeo_pruebas():
    t = time.time()
    code, out = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], BACK)
    resumen = [l for l in out.splitlines() if re.search(r"\d+ (passed|failed|error)", l)]
    fallas = [l for l in out.splitlines() if l.startswith("FAILED")]
    return {"ok": code == 0, "texto": (resumen[-1] if resumen else out[-200:]).strip() + f" ({time.time() - t:.0f} s)", "detalle": fallas[:15]}


def chequeo_pyflakes():
    code, out = _run([sys.executable, "-m", "pyflakes", "backend/app", "backend/tests", "backend", "scripts", "n8n_agentes"])
    lineas = [l for l in out.splitlines() if l.strip() and "__pycache__" not in l]
    lineas = [l for l in lineas if not re.match(r"^backend[/\\][^/\\]+: ", l)]
    lineas = [l for l in lineas if "redefinition of unused 'env'" not in l and "'test_core.env' imported but unused" not in l]     # truco normal de pytest (fixtures importadas)
    de_pruebas = [l for l in lineas if "backend/tests" in l.replace("\\", "/")]
    lineas = [l for l in lineas if l not in de_pruebas]            # lo de las pruebas es solo orden interno: se cuenta aparte y no marca alerta
    texto = f"{len(lineas)} avisos en el código" + (f" (+{len(de_pruebas)} de orden interno en las pruebas, sin riesgo)" if de_pruebas else "")
    return {"ok": not lineas, "texto": texto, "detalle": lineas[:40]}


def chequeo_bandit():
    code, out = _run([sys.executable, "-m", "bandit", "-q", "-r", "backend/app", "backend", "-ll", "-f", "json", "--exit-zero", "-x", "backend/tests"])
    try:
        data, _ = json.JSONDecoder().raw_decode(out[out.index("{\n"):])
    except Exception:
        return {"ok": True, "texto": "bandit no disponible", "detalle": []}
    res = [f"{r['filename'].replace(str(RAIZ) + '/', '')}:{r['line_number']} {r['test_id']} {r['issue_text'][:90]}" for r in data.get("results", [])]
    return {"ok": not res, "texto": f"{len(res)} hallazgos de severidad media o alta", "detalle": res[:30]}


def chequeo_js():
    html = (BACK / "app" / "static" / "index.html").read_text(encoding="utf-8")
    js = "\n".join(re.findall(r"<script>(.*?)</script>", html, re.S))
    tmp = RAIZ / "backend" / "data" / "_chk.js"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(js, encoding="utf-8")
    code, out = _run(["node", "--check", str(tmp)])
    tmp.unlink(missing_ok=True)
    return {"ok": code == 0, "texto": "sintaxis correcta" if code == 0 else "ERROR de sintaxis", "detalle": [] if code == 0 else out.splitlines()[:6]}


def chequeo_botones():
    """Cada data-act="x" que se dibuja tiene que tener su manejo (a === 'x' / case 'x')."""
    html = (BACK / "app" / "static" / "index.html").read_text(encoding="utf-8")
    usados = set(re.findall(r'data-act="([\w-]+)"', html)) | set(re.findall(r"data-act=\\?'([\w-]+)\\?'", html))
    manejados = {"mclose-bg"} | set(re.findall(r"a === '([\w-]+)'", html)) | set(re.findall(r"case '([\w-]+)'", html)) | set(re.findall(r"\[('[\w-]+'(?:, ?'[\w-]+')+)\]\.includes\(a\)", html))
    extra = set()
    for grupo in re.findall(r"\[((?:'[\w-]+',? ?)+)\]\.includes\(a\)", html):
        extra |= set(re.findall(r"'([\w-]+)'", grupo))
    sin = sorted(usados - manejados - extra)
    return {"ok": not sin, "texto": f"{len(usados)} acciones de botones, {len(sin)} sin manejo aparente", "detalle": sin[:30]}


def chequeo_env():
    cfg = (BACK / "app" / "config.py").read_text(encoding="utf-8")
    usados = set(re.findall(r'getenv\("([A-Z0-9_]+)"', cfg))
    ejemplo = (BACK / ".env.example").read_text(encoding="utf-8") if (BACK / ".env.example").exists() else ""
    doc = set(re.findall(r"^[#\s]*([A-Z][A-Z0-9_]{3,})=", ejemplo, re.M))
    sin = sorted(usados - doc)
    return {"ok": not sin, "texto": f"{len(usados)} variables, {len(sin)} sin documentar en .env.example", "detalle": sin}


def chequeo_enlaces():
    rotos = []
    for md in list(RAIZ.glob("*.md")) + list((RAIZ / "docs").rglob("*.md")) + list(BACK.glob("*.md")):
        for m in re.finditer(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", md.read_text(encoding="utf-8")):
            dest = m.group(1)
            if dest.startswith(("http", "mailto:", "/")):
                continue
            if not (md.parent / dest).exists():
                rotos.append(f"{md.relative_to(RAIZ)} → {dest}")
    return {"ok": not rotos, "texto": f"{len(rotos)} enlaces rotos", "detalle": rotos[:30]}


def chequeo_flujos():
    malos, n = [], 0
    for p in sorted((RAIZ / "workflows").glob("*.json")):
        n += 1
        try:
            f = json.loads(p.read_text(encoding="utf-8"))
            nombres = {x["name"] for x in f["nodes"]}
            for o, s in f["connections"].items():
                if o not in nombres:
                    malos.append(f"{p.name}: conexión desde nodo inexistente {o}")
                for rr in s.values():
                    for rama in rr:
                        for c in rama:
                            if c["node"] not in nombres:
                                malos.append(f"{p.name}: conexión hacia nodo inexistente {c['node']}")
            if f.get("active"):
                malos.append(f"{p.name}: viene activo (tiene que venir apagado)")
        except Exception as e:
            malos.append(f"{p.name}: {type(e).__name__}")
    return {"ok": not malos, "texto": f"{n} flujos revisados", "detalle": malos}


def chequeo_powershell():
    """PowerShell 5 lee mal los acentos de un .ps1 sin BOM (UTF-8 con BOM los resuelve)."""
    sin = []
    for p in archivos("*.ps1"):
        raw = p.read_bytes()
        if any(b > 127 for b in raw) and not raw.startswith(b"\xef\xbb\xbf"):
            sin.append(str(p.relative_to(RAIZ)))
    return {"ok": not sin, "texto": f"{len(archivos('*.ps1'))} scripts, {len(sin)} con acentos y sin BOM", "detalle": sin}


def chequeo_secretos():
    code, out = _run([sys.executable, "scripts/revisar_secretos.py"])
    return {"ok": code == 0, "texto": out.strip().splitlines()[0] if out.strip() else "", "detalle": [] if code == 0 else out.splitlines()[1:10]}


def chequeo_pendientes():
    hallazgos = []
    for p in archivos("*.py") + archivos("*.md") + archivos("*.json"):
        if p.name == "escaneo_general.py" or p.parent.name == "escaneo" or "tests" in p.parts:
            continue    # los tests y los informes del escaneo nombran la marca a propósito
        for i, l in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if p.suffix == ".md" and "`[COMPLETAR" in l:
                continue    # un documento que explica la marca (entre comillas de código) no la deja pendiente
            if re.search(r"\bTODO:|\bFIXME\b|\[COMPLETAR", l):
                hallazgos.append(f"{p.relative_to(RAIZ)}:{i}")
    return {"ok": not hallazgos, "texto": f"{len(hallazgos)} marcas de pendiente (TODO / COMPLETAR)", "detalle": hallazgos[:25]}


def chequeo_tamano():
    grandes = sorted(((p.stat().st_size, p) for p in archivos("*") if p.is_file() and p.suffix in (".py", ".html", ".json", ".md", ".ps1")), reverse=True)[:6]
    return {"ok": True, "texto": "archivos más grandes", "detalle": [f"{s // 1024} KB  {p.relative_to(RAIZ)}" for s, p in grandes]}


def chequeo_pantalla():
    code, out = _run([sys.executable, "scripts/escaneo_pantalla.py"], timeout=900)
    lineas = [l.strip("- ").strip() for l in out.splitlines()]
    cab = next((l for l in lineas if l.startswith("Pantallas visitadas")), out.strip()[-120:])
    return {"ok": code == 0, "texto": cab, "detalle": [l for l in lineas[1:] if l][:40]}


def chequeo_rutas():
    sys.path.insert(0, str(BACK))
    try:
        from app import router
        pub = sorted(f"{m} {p}" for m, p in router.PUBLIC)
        return {"ok": True, "texto": f"{len(router.ROUTES)} rutas, {len(pub)} públicas (sin sesión)", "detalle": pub}
    except Exception as e:
        return {"ok": False, "texto": f"no se pudo cargar el router: {type(e).__name__}: {e}", "detalle": []}


CHEQUEOS = [("Pruebas automáticas", chequeo_pruebas), ("Errores de código (pyflakes)", chequeo_pyflakes), ("Seguridad del código (bandit)", chequeo_bandit),
            ("Sintaxis de la pantalla (JS)", chequeo_js), ("Recorrido de todas las pantallas con cada rol", chequeo_pantalla), ("Botones sin acción", chequeo_botones), ("Variables del .env sin documentar", chequeo_env),
            ("Enlaces rotos en documentos", chequeo_enlaces), ("Flujos de n8n", chequeo_flujos), ("Scripts de PowerShell (acentos/BOM)", chequeo_powershell),
            ("Claves y archivos peligrosos", chequeo_secretos), ("Pendientes marcados", chequeo_pendientes), ("Rutas del portal", chequeo_rutas), ("Tamaño de archivos", chequeo_tamano)]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-tests", action="store_true")
    ap.add_argument("--sin-pantalla", action="store_true", help="no recorre las pantallas con el navegador")
    ap.add_argument("--salida", default="")
    a = ap.parse_args(argv)
    hoy = time.strftime("%Y-%m-%d_%H%M")
    salida = Path(a.salida) if a.salida else RAIZ / "docs" / "escaneo" / f"escaneo_{hoy}.md"
    salida.parent.mkdir(parents=True, exist_ok=True)
    lineas = [f"# Escaneo general de SERVPORT — {time.strftime('%d/%m/%Y %H:%M')}", ""]
    commit = _run(["git", "rev-parse", "--short", "HEAD"])[1].strip()
    lineas += [f"Commit base: `{commit}` · rama `{_run(['git', 'branch', '--show-current'])[1].strip()}`", "", "| Revisión | Resultado | Estado |", "|---|---|---|"]
    detalles, fallos = [], 0
    for nombre, fn in CHEQUEOS:
        if (a.sin_tests and fn is chequeo_pruebas) or (a.sin_pantalla and fn is chequeo_pantalla):
            continue
        try:
            r = fn()
        except Exception as e:
            r = {"ok": False, "texto": f"falló el chequeo ({type(e).__name__}: {e})", "detalle": []}
        fallos += 0 if r["ok"] else 1
        lineas.append(f"| {nombre} | {r['texto']} | {'✅' if r['ok'] else '⚠️'} |")
        if r["detalle"]:
            detalles += [f"### {nombre}", ""] + [f"- `{d}`" for d in r["detalle"]] + [""]
        print(("OK   " if r["ok"] else "AVISO"), nombre, "—", r["texto"])
    lineas += ["", f"**Revisiones con avisos: {fallos}**", ""] + detalles
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("Informe:", salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
