#!/usr/bin/env python3
"""Prepara las caras de Lexa a partir de la hoja de ánimos (siete insignias redondas en una sola imagen).

Uso (desde la raíz del repositorio):
    python scripts/lexa_avatar/preparar_hoja.py --hoja RUTA/hoja_de_animos.png

Qué hace:
  1. Encuentra las siete insignias por el color de su aro (en la hoja están un poco estiradas a lo alto: acá se les devuelve la forma redonda).
  2. Las alinea contra «neutral» con una transformación afín calculada sobre los anteojos (SIFT + ECC). Esa alineación NO se aplica a las imágenes quietas:
     el motor la usa solo mientras se pasa de un ánimo a otro, para que los anteojos y los ojos de las dos imágenes coincidan durante el cruce.
  3. Recorta cada insignia a un cuadro de 300×300 y arma, para cada ojo, un parche de párpado cerrado (piel que se rellena alrededor del ojo y una línea de pestañas),
     que el motor mezcla por encima para el parpadeo y el guiño. Los contornos de los ojos están a mano en OJOS (coordenadas de la insignia normalizada de 400 px).
  4. Empaqueta todo en un solo WebP (backend/app/static/lexa_caras.webp) y escribe el bloque LX_ATLAS de backend/app/static/index.html.

Necesita: numpy, opencv-python (con SIFT) y Pillow con soporte de WebP.
No toca ninguna imagen original: lee la hoja y escribe solo en la carpeta de salida.
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ORDEN = ["neutral", "feliz", "celebrando", "pensando", "no_se", "empatica", "sorprendida"]
FILA_ARRIBA = ["neutral", "feliz", "celebrando"]          # la hoja trae 3 insignias arriba (junto a la foto de referencia) y 4 abajo
FILA_ABAJO = ["pensando", "no_se", "empatica", "sorprendida"]
N = 400                       # lado de la insignia normalizada (el aro mide unos 370 px)
RECORTE = (20, 380)           # parte de la insignia que se conserva (cuadrada)
T = 300                       # lado de cada imagen quieta dentro del atlas
F = T / (RECORTE[1] - RECORTE[0])
COLUMNAS = 4
R0 = 146                      # radio (en px del cuadro de T) hasta donde se confía en la imagen: más afuera estaba el aro de la hoja; se reemplaza estirando el borde

# abertura de cada ojo (polígono a mano, coordenadas de la insignia normalizada de 400 px). L = ojo de la izquierda de quien mira. «celebrando» tiene los ojos cerrados.
OJOS = {
    "neutral": {
        "L": [(140.5, 177), (142.5, 173.5), (146, 171), (151, 169.2), (157, 168.2), (164, 168), (171, 169), (176, 171.5), (179.5, 176), (181, 181), (178, 184.5), (172, 187.5), (165, 189), (158, 189.5), (151, 188), (145.5, 184.5), (141.5, 181)],
        "R": [(218, 178), (220, 172), (224, 167), (230, 163.5), (238, 161.5), (246, 161), (253, 162), (258.5, 165), (262.5, 170), (264.5, 175.5), (261, 179), (255, 181.5), (248, 183), (240, 183.5), (232, 183), (225, 181.5), (220, 180)],
    },
    "feliz": {
        "L": [(140.5, 180.5), (144, 176), (150, 172.5), (158, 170), (166, 169.8), (173, 172), (177.5, 176.5), (179, 181), (177.5, 185), (172, 188), (164, 189.7), (155, 189), (148, 186.5), (143, 183.5)],
        "R": [(217.5, 177), (219.5, 171), (223, 165.5), (230, 160.5), (239, 157.8), (248, 157.5), (256, 159.5), (261, 163.5), (264, 168.5), (262.5, 173.5), (258, 177.5), (251, 181), (242, 183), (233, 182.5), (225, 180.5), (220, 179)],
    },
    "pensando": {
        "L": [(141, 187), (142.5, 181.5), (146, 177.5), (151, 174), (158, 171.5), (167, 171), (174, 173.5), (178.5, 178), (180.5, 184), (178.5, 189.5), (172, 192.8), (163, 194), (153, 194), (146, 192), (142, 189.5)],
        "R": [(221.5, 178), (222.5, 173), (226, 167.5), (231, 162.5), (238, 159), (247, 157), (256, 158), (262.5, 162), (266.5, 167), (266.5, 172), (262.5, 176.5), (256, 179.5), (247, 181.5), (238, 182.5), (229, 181.5), (224, 180)],
    },
    "no_se": {
        "L": [(143.5, 171), (145.5, 166.5), (150, 163), (157, 160), (165, 158.8), (172, 160), (177.5, 163.5), (180, 169), (179, 174.5), (174.5, 178.8), (167, 181), (159, 181), (152, 178.5), (147, 175), (144.5, 173)],
        "R": [(219.5, 185), (221.5, 180), (225, 175), (231, 171), (238.5, 169), (248, 168.8), (257, 171.5), (264.5, 176), (268.5, 181), (266, 186), (260, 189.5), (251, 191), (241, 189.8), (231, 187.8), (224, 186.5)],
    },
    "empatica": {
        "L": [(141.5, 186), (143.5, 181.5), (148, 177.5), (154, 174.5), (162, 173), (170, 173.2), (176, 177), (179.5, 183), (178, 188.5), (172, 192), (164, 193.8), (155, 193), (148, 190.5), (143, 188.3)],
        "R": [(218, 178), (220, 171.5), (224, 166.5), (230, 162.5), (238, 159.5), (247, 158), (255, 159.5), (261, 164), (264, 169), (262.5, 173.5), (257, 177), (249, 179.5), (240, 180.5), (231, 180.5), (224, 179.5)],
    },
    "sorprendida": {
        "L": [(145, 175), (146.5, 170), (150, 166), (157, 162.8), (166, 161.2), (174, 162.8), (179.5, 168), (181, 174), (178.5, 180), (172.5, 183.7), (163, 185.2), (154, 183.5), (148, 179.5)],
        "R": [(221.5, 173), (223.5, 167), (227.5, 161.5), (234, 157.5), (244, 155), (255, 155.5), (263, 159.5), (268, 166), (267.5, 172.5), (262.5, 177.5), (255, 181), (245, 183), (235, 182.5), (228, 179.5), (223.5, 176.5)],
    },
}


# ---------------------------------------------------------------- 1. insignias
def insignias(hoja):
    """devuelve {ánimo: imagen RGB de N×N con la insignia redonda y centrada} y los datos del aro de cada una"""
    b = hoja.astype(int)
    aro = ((abs(b[..., 0] - 185) < 22) & (abs(b[..., 1] - 220) < 18) & (abs(b[..., 2] - 232) < 16)).astype(np.uint8) * 255
    n, lab, st, _ = cv2.connectedComponentsWithStats(aro, 8)
    comp = [i for i in range(1, n) if st[i, 4] > 800]
    if len(comp) != 7:
        raise SystemExit(f"Esperaba 7 aros y encontré {len(comp)}: ¿es la hoja de ánimos de siempre?")
    centro_y = hoja.shape[0] / 2
    datos = []
    for i in comp:
        x, y, w, h, _ = st[i]
        datos.append({"i": i, "cx": x + (w - 1) / 2, "cy": y + (h - 1) / 2, "w": w, "h": h})
    arriba = sorted([d for d in datos if d["cy"] < centro_y], key=lambda d: d["cx"])
    abajo = sorted([d for d in datos if d["cy"] >= centro_y], key=lambda d: d["cx"])
    if len(arriba) != 3 or len(abajo) != 4:
        raise SystemExit("La hoja no tiene 3 insignias arriba y 4 abajo.")
    out, info = {}, {}
    for nombre, d in zip(FILA_ARRIBA + FILA_ABAJO, arriba + abajo):
        k = d["h"] / d["w"]                                  # el aro sale estirado a lo alto: se le devuelve la forma redonda
        M = np.array([[1, 0, d["cx"] - N / 2], [0, k, d["cy"] - N / 2 * k]], np.float32)
        out[nombre] = cv2.warpAffine(hoja, M, (N, N), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        info[nombre] = {"cx": d["cx"], "cy": d["cy"], "ancho": d["w"], "alto": d["h"], "estirado": round(k, 4)}
    return out, info


# ---------------------------------------------------------------- 2. alineación
def _oscuro(g):
    f = np.clip(((255 - g.astype(np.float32)) / 255.0 - 0.55) / 0.35, 0, 1)       # solo lo realmente oscuro: la montura
    return cv2.GaussianBlur(f, (0, 0), 2.0)


def alinear(norm):
    """transformación afín (2×3) de cada ánimo a «neutral», en coordenadas de la insignia normalizada"""
    cv2.setRNGSeed(12345)
    gris = {k: cv2.cvtColor(v, cv2.COLOR_RGB2GRAY) for k, v in norm.items()}
    ref = gris["neutral"]
    sift = cv2.SIFT_create(nfeatures=2000, contrastThreshold=0.02)

    def rasgos(g, caja):
        m = np.zeros(g.shape, np.uint8)
        x0, y0, x1, y1 = caja
        m[y0:y1, x0:x1] = 255
        return sift.detectAndCompute(g, m)

    kr, dr = rasgos(ref, (95, 110, 325, 260))
    bf = cv2.BFMatcher()
    roi = np.zeros(ref.shape, np.uint8)
    roi[118:250, 88:325] = 255

    def error(M, g):
        w = cv2.warpAffine(g, M, (N, N), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return float(np.abs(_oscuro(ref) - _oscuro(w))[roi > 0].mean())

    res = {"neutral": np.array([[1, 0, 0], [0, 1, 0]], np.float64)}
    info = {}
    for nombre in ORDEN[1:]:
        g = gris[nombre]
        k, d = rasgos(g, (60, 70, 360, 290))
        ms = bf.knnMatch(d, dr, k=2)
        bien = [m for m, mm in (p for p in ms if len(p) == 2) if m.distance < 0.8 * mm.distance]
        if len(bien) < 6:
            raise SystemExit(f"{nombre}: pocos puntos en común con «neutral» ({len(bien)})")
        src = np.float32([k[m.queryIdx].pt for m in bien])
        dst = np.float32([kr[m.trainIdx].pt for m in bien])
        M0, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=2.5, maxIters=5000, confidence=0.995)
        M0 = M0.astype(np.float32)
        cand = [(error(M0, g), "sift", M0)]
        for modo, etiqueta in ((cv2.MOTION_EUCLIDEAN, "euclidea"), (cv2.MOTION_AFFINE, "afin")):
            W = cv2.invertAffineTransform(M0).astype(np.float32)
            try:
                _, W = cv2.findTransformECC(_oscuro(ref), _oscuro(g), W, modo, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 400, 1e-7), roi, 7)
            except cv2.error:
                continue
            M = cv2.invertAffineTransform(W)
            cand.append((error(M, g), etiqueta, M))
        cand.sort(key=lambda c: c[0])
        res[nombre] = cand[0][2].astype(np.float64)
        info[nombre] = {"metodo": cand[0][1], "error": round(cand[0][0], 4)}
    return res, info


def a_tile(M):
    """pasa una transformación de la insignia normalizada (400 px) a coordenadas del cuadro de T px: S·M·S⁻¹"""
    S = np.array([[F, 0, -RECORTE[0] * F], [0, F, -RECORTE[0] * F], [0, 0, 1]])
    M3 = np.vstack([M, [0, 0, 1]])
    return (S @ M3 @ np.linalg.inv(S))[:2]


def extender(img):
    """rellena lo que queda fuera del círculo de radio R0 repitiendo, hacia afuera, el color del borde (el aro y el blanco de la hoja no deben verse nunca)"""
    h, w = img.shape[:2]
    cy, cx = (h - 1) / 2, (w - 1) / 2
    Y, X = np.mgrid[0:h, 0:w].astype(np.float32)
    dx, dy = X - cx, Y - cy
    r = np.sqrt(dx * dx + dy * dy)
    k = np.where(r > R0, R0 / np.maximum(r, 1e-3), 1.0).astype(np.float32)
    return cv2.remap(img, cx + dx * k, cy + dy * k, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


# ---------------------------------------------------------------- 3. parches de párpado cerrado
def _elipse(r):
    r = max(1, int(round(r)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _mascara(forma, poly, dil, s=4):
    h, w = forma[:2]
    m = np.zeros((h * s, w * s), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(poly) * s).astype(np.int32)], 255)
    if dil > 0:
        k = int(dil * 2 * s) | 1
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA)


def _piel(img, m, esc):
    """piel lisa para rellenar el ojo: el borde se arma solo con piel (donde había marco o pestañas se usa un ajuste lineal de la piel de alrededor) y se rellena por inpaint"""
    mb = (m > 40).astype(np.uint8)
    anillo = (cv2.dilate(mb, _elipse(10 * esc)) > 0) & (cv2.dilate(mb, _elipse(3 * esc)) == 0)
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    Hh, S, V = [hsv[..., i].astype(np.float32) for i in range(3)]
    es_piel = (Hh >= 2) & (Hh <= 19) & (S >= 55) & (S <= 185) & (V >= 125)
    ys, xs = np.nonzero(anillo & es_piel)
    if len(xs) < 30:
        raise SystemExit("Hay poca piel alrededor de un ojo: revisar el polígono en OJOS.")
    cx, cy = xs.mean(), ys.mean()
    X = np.stack([np.ones(len(xs)), (xs - cx) / (20 * esc), (ys - cy) / (20 * esc)], 1)
    Y, Xg = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    G = np.stack([np.ones(Xg.shape), (Xg - cx) / (20 * esc), (Y - cy) / (20 * esc)], -1)
    ajuste = np.zeros(img.shape, np.float32)
    for c in range(3):
        b = img[ys, xs, c].astype(np.float32)
        ww = np.ones(len(xs), np.float32)
        for _ in range(4):
            coef = np.linalg.lstsq(X * ww[:, None], b * ww, rcond=None)[0]
            ww = 1 / (1 + (np.abs(X @ coef - b) / 6) ** 2)
        ajuste[..., c] = np.clip(G @ coef, b.min(), b.max())
    cerca = (cv2.dilate(mb, _elipse(4 * esc)) > 0) & (mb == 0)
    src = img.astype(np.float32).copy()
    malo = cerca & ~es_piel
    src[malo] = ajuste[malo]
    return cv2.inpaint(np.clip(src, 0, 255).astype(np.uint8), cv2.dilate(mb, _elipse(1 * esc)), max(3, int(round(5 * esc))), cv2.INPAINT_TELEA).astype(np.float32)


def parche(img, poly, lado, esc, grosor=2.8, color=(44, 22, 17), sombra=0.04):
    """parche de ojo cerrado (RGBA en [0,1], tamaño de img) para un ojo; poly está en píxeles de img. lado: 'L' o 'R' (de qué lado están las pestañas de afuera)"""
    h, w = img.shape[:2]
    m = _mascara(img.shape, poly, 2.5 * esc)
    al = cv2.GaussianBlur(m.astype(np.float32) / 255.0, (0, 0), 1.1 * esc)[..., None]
    piel = _piel(img, m, esc)
    ys = np.nonzero(m > 10)[0]
    y0, y1 = ys.min(), ys.max()
    v = np.clip((np.arange(h, dtype=np.float32) - y0) / max(1, (y1 - y0)), 0, 1)[:, None, None]
    piel = cv2.GaussianBlur(piel * (1 - sombra * (1 - v)), (0, 0), 1.0 * esc)
    P = np.array(poly, np.float32)
    p0, p1 = P[int(np.argmin(P[:, 0]))], P[int(np.argmax(P[:, 0]))]
    ancho = float(np.linalg.norm(p1 - p0))
    ymed = (P[:, 1].min() + P[:, 1].max()) / 2
    s = 6
    capa = np.zeros((h * s, w * s), np.float32)
    n = 48
    pts = []
    for k in range(n + 1):
        u = k / n
        x = p0[0] + (p1[0] - p0[0]) * u
        y = p0[1] + (p1[1] - p0[1]) * u + (ymed - (p0[1] + p1[1]) / 2) * 0.7 * math.sin(math.pi * u) + 0.075 * ancho * math.sin(math.pi * u)
        pts.append((x, y))
    for k in range(n):
        u = (k + .5) / n
        gr = grosor * esc * (0.3 + 0.7 * math.sin(math.pi * u) ** 0.6)
        cv2.line(capa, (int(pts[k][0] * s), int(pts[k][1] * s)), (int(pts[k + 1][0] * s), int(pts[k + 1][1] * s)), 1.0, max(1, int(gr * s)), cv2.LINE_AA)
    ext, sg = (pts[0], -1) if lado == "L" else (pts[-1], 1)                       # unas pestañas cortas en la esquina de afuera
    for dx, dy, L in [(2.5, 1.6, 5.0), (3.6, .2, 4.4), (1.2, 2.7, 3.6)]:
        a = (int(ext[0] * s), int(ext[1] * s))
        b = (int((ext[0] + sg * dx * L / 3 * esc) * s), int((ext[1] + dy * L / 3 * esc) * s))
        cv2.line(capa, a, b, 1.0, max(1, int(grosor * .55 * esc * s)), cv2.LINE_AA)
    capa = cv2.resize(capa, (w, h), interpolation=cv2.INTER_AREA)[..., None]
    col = np.array(color, np.float32)[None, None, :] / 255.0
    A = 1 - (1 - al) * (1 - capa)                                                  # cuánto cubre el parche (piel + pestañas)
    rgb = (piel / 255.0 * al * (1 - capa) + col * capa) / np.maximum(A, 1e-4)      # color sin premultiplicar: al dibujarlo con alfa A sobre la imagen da el ojo cerrado exacto
    return np.concatenate([np.clip(rgb, 0, 1), A], -1)


# ---------------------------------------------------------------- 4. atlas
def alinear4(v):
    return int(math.ceil(v / 4.0)) * 4


def empacar(tiles, parches):
    """atlas: imágenes quietas en 4 columnas y, debajo, una tira con los parches (todo alineado a múltiplos de 4 para que las copias a ½ y ¼ caigan justo)"""
    filas = math.ceil(len(ORDEN) / COLUMNAS)
    W = COLUMNAS * T
    y_tira = filas * T
    x = y = 0
    alto = 0
    lugares = {}
    for clave, (rgba, (dx, dy)) in parches.items():
        h, w = rgba.shape[:2]
        if x + w > W:
            x, y = 0, y + alto + 4
            alto = 0
        lugares[clave] = (x, y_tira + y)
        x += alinear4(w + 4)
        alto = max(alto, h)
    H = y_tira + y + alinear4(alto + 4)
    atlas = np.zeros((H, W, 4), np.uint8)
    pos = {}
    for i, nombre in enumerate(ORDEN):
        px, py = (i % COLUMNAS) * T, (i // COLUMNAS) * T
        atlas[py:py + T, px:px + T, :3] = tiles[nombre]
        atlas[py:py + T, px:px + T, 3] = 255
        pos[nombre] = [px, py]
    ojos = {}
    for (nombre, lado), (rgba, (dx, dy)) in parches.items():
        h, w = rgba.shape[:2]
        sx, sy = lugares[(nombre, lado)]
        atlas[sy:sy + h, sx:sx + w] = np.round(rgba * 255).astype(np.uint8)
        ojos.setdefault(nombre, {})[lado] = {"sx": sx, "sy": sy, "sw": w, "sh": h, "dx": dx, "dy": dy}
    return atlas, pos, ojos


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hoja", required=True, help="imagen con las siete insignias (hoja de ánimos)")
    ap.add_argument("--salida", default=str(Path(__file__).resolve().parents[2] / "backend" / "app" / "static"), help="carpeta donde se escribe lexa_caras.webp y se actualiza index.html")
    ap.add_argument("--version", default="2", help="versión de la imagen (se usa en la URL para que el navegador la baje de nuevo)")
    ap.add_argument("--calidad", type=int, default=86)
    ap.add_argument("--control", help="si se pasa, guarda acá un PNG de control (imágenes quietas con y sin ojos cerrados)")
    ap.add_argument("--sin-index", action="store_true", help="no modificar index.html (solo escribir la imagen y mostrar el bloque)")
    a = ap.parse_args()

    hoja = np.array(Image.open(a.hoja).convert("RGB"))
    norm, aros = insignias(hoja)
    alin, info = alinear(norm)
    print("alineación contra «neutral»:", json.dumps(info, ensure_ascii=False))

    tiles = {k: extender(cv2.resize(v[RECORTE[0]:RECORTE[1], RECORTE[0]:RECORTE[1]], (T, T), interpolation=cv2.INTER_AREA)) for k, v in norm.items()}
    parches = {}
    for nombre, lados in OJOS.items():
        for lado, poly in lados.items():
            pts = [((x - RECORTE[0]) * F, (y - RECORTE[0]) * F) for x, y in poly]
            rgba = parche(tiles[nombre], pts, lado, F)
            ys, xs = np.nonzero(rgba[..., 3] > 0.004)
            x0, x1, y0, y1 = max(0, xs.min() - 1), xs.max() + 2, max(0, ys.min() - 1), ys.max() + 2
            x1, y1 = x0 + alinear4(x1 - x0), y0 + alinear4(y1 - y0)
            x1, y1 = min(x1, T), min(y1, T)
            parches[(nombre, lado)] = (rgba[y0:y1, x0:x1], (int(x0), int(y0)))
    atlas, pos, ojos = empacar(tiles, parches)
    H, W = atlas.shape[:2]
    out_dir = Path(a.salida)
    webp = out_dir / "lexa_caras.webp"
    Image.fromarray(atlas, "RGBA").save(webp, "WEBP", quality=a.calidad, method=6, alpha_quality=100)
    kb = webp.stat().st_size / 1024
    # prueba: lo que quedó en el WebP se parece a lo que se quería
    leido = np.array(Image.open(webp).convert("RGBA")).astype(np.float32)
    dif = np.abs(leido[..., :3] - atlas[..., :3].astype(np.float32))[atlas[..., 3] > 0]
    print(f"{webp}  {W}×{H}  {kb:.0f} KB  diferencia media con el original: {dif.mean():.2f}/255")

    A = {}
    for nombre in ORDEN[1:]:
        M = a_tile(alin[nombre])
        A[nombre] = [round(float(v), 5) for v in (M[0, 0], M[1, 0], M[0, 1], M[1, 1], M[0, 2], M[1, 2])]        # a,b,c,d,e,f de canvas.transform
    datos = {"v": a.version, "W": W, "H": H, "T": T, "tiles": pos, "A": A, "ojos": ojos}
    bloque = "/*LX_ATLAS:inicio (lo escribe scripts/lexa_avatar/preparar_hoja.py)*/\nconst LX_ATLAS = " + json.dumps(datos, separators=(",", ":")) + ";\n/*LX_ATLAS:fin*/"
    if a.sin_index:
        print(bloque)
    else:
        idx = out_dir / "index.html"
        txt = idx.read_text(encoding="utf-8")
        nuevo, n = re.subn(r"/\*LX_ATLAS:inicio.*?LX_ATLAS:fin\*/", lambda _m: bloque, txt, flags=re.S)
        if n != 1:
            raise SystemExit("No encontré el bloque LX_ATLAS en index.html")
        idx.write_text(nuevo, encoding="utf-8")
        print("index.html actualizado")

    if a.control:
        cols = []
        for nombre in ORDEN:
            t = tiles[nombre].copy().astype(np.float32) / 255
            ab = t.copy()
            for lado in "LR":
                if (nombre, lado) in parches:
                    rgba, (dx, dy) = parches[(nombre, lado)]
                    h, w = rgba.shape[:2]
                    reg = ab[dy:dy + h, dx:dx + w]
                    ab[dy:dy + h, dx:dx + w] = reg * (1 - rgba[..., 3:]) + rgba[..., :3] * rgba[..., 3:]
            cols.append(np.vstack([t, ab]))
        Image.fromarray((np.hstack(cols) * 255).astype(np.uint8)).save(a.control)
        print("control:", a.control)


if __name__ == "__main__":
    sys.exit(main())
