#!/usr/bin/env python3
"""Arma las capas de la cara de Lexa a partir de la foto de referencia (render 3D de 320x320 que mandó Nico el 16/12/2026).

Uso (desde la raíz del repositorio):
    python scripts/lexa_avatar/preparar_capas.py --foto RUTA/IMG_9684.jpeg

Qué hace (todo en las coordenadas de la foto original, 320x320):
  1. Recorta a la figura del fondo blanco (transparencia con bordes suaves: desmezcla el borde contra el blanco).
  2. Quita el atuendo original (chaleco gris, mangas rojas) y dibuja una remera blanca con escote redondo (cuello extendido por debajo y sombra del pelo).
  3. Separa lo que se mueve: cejas y boca salen como capas sueltas, y el hueco que dejan se rellena con piel (la boca, con una interpolación armónica).
     También arma los parches de piel de los párpados. Cada capa se calcula para que, sin mover nada, el resultado sea IDÉNTICO a la foto
     (en la cara: diferencia máxima ~18/255 en unos pocos píxeles de los bordes de los labios, promedio ~0,12).
  4. Junta todo en un solo PNG (atlas, cada capa alineada a múltiplos de 4 px y con 4 px libres alrededor) y escribe las posiciones en un bloque de index.html.
La foto original NO se guarda en el repositorio. Los ojos y la boca animada se dibujan en el navegador (ver «Lexa: la cara» en index.html).
Dependencias: numpy, scipy, scikit-image, opencv-python y Pillow.
"""
import argparse, json, re, sys
from pathlib import Path
import numpy as np, cv2
from PIL import Image
from scipy import ndimage as ndi

RAIZ = Path(__file__).resolve().parents[2]
SS = 4

# ---- polígonos trazados a mano sobre la foto (x, y en píxeles de la imagen original) ----
EDGE = [(0,257),(46,257),(70,254),(80,253),(92,253.5),(101,254),(108,247),(116,239),(123,232),(126.5,232),(127,238),(128,243),(131,245.5),(140,247.8),(150,247.8),(160,244),(170,236),(178,228),(183,222.5),(185,220.5),
        (190,219.5),(197,218.5),(200,214),(204,211.8),(207,213.5),(210,220),(214,223),(230,223.5),(234,218),(238,208),(250,205),(320,205)]          # debajo de esta línea es cuerpo
NECK = [(126.5,232),(127,238),(128,243),(131,245.5),(140,247.8),(150,247.8),(160,244),(170,236),(178,228),(183,222.5)]
TEE_L = [(58,330),(62,312),(67,296),(73,280),(80,266),(88,254),(94,246),(104,239),(114,233),(122,229),(126.5,232)]
TEE_R = [(183,222.5),(185,218),(193,213.5),(203,210),(211,212),(220,215.5),(232,219.5),(241,226),(250,236),(257,249),(263,265),(267,284),(271,304),(275,330)]
MOUTH = [(123,173),(126,171.5),(131,172.5),(138,173.3),(146,173.8),(154,173.6),(161,172.8),(167,171),(171,169.5),(176,171),(177.5,175),(175,179),(170,182),(163,187),(156,191.5),(149,193),(141,192.5),(134,189.5),(129,184),(125,178)]
EYE_L = [(111.3,136.5),(112.3,134.6),(115,133.2),(120,132.9),(126,132.9),(131,133.3),(134,134.4),(137.5,136.5),(139,139.2),(137.8,142),(134,143.6),(129,144),(124,143.9),(119,144.2),(115,144.4),(112.6,142.2),(111.3,139.5)]
EYE_R = [(164.8,137.2),(166,133.5),(168.5,131.2),(173,130.3),(179,130.1),(185,130.2),(188.6,130.9),(190.4,133.5),(190.8,136.5),(189.2,139.8),(186,141.8),(180,142.8),(174,142.8),(169,142.2),(166,140.5)]


def pmask(pts, H, W, ss=SS):
    m = np.zeros((H*ss, W*ss), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(pts)*ss).astype(np.int32)], 255, lineType=cv2.LINE_AA)
    return cv2.resize(m, (W, H), interpolation=cv2.INTER_AREA)/255.0


def pmask_grow(pts, H, W, grow, ss=SS):
    """Máscara suave de un polígono agrandado `grow` píxeles hacia afuera (se agranda en alta resolución y se promedia: bordes sin escalones)."""
    m = np.zeros((H*ss, W*ss), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(pts)*ss).astype(np.int32)], 255, lineType=cv2.LINE_8)
    r = max(1, int(round(grow*ss)))
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*r+1, 2*r+1)))
    return cv2.resize(m, (W, H), interpolation=cv2.INTER_AREA)/255.0


def recorte(rgb):
    """Transparencia: fondo blanco conectado al borde; en el borde se desmezcla el color contra el blanco."""
    H, W = rgb.shape[:2]
    cand = rgb.min(axis=2) >= 215
    lab, _ = ndi.label(cand)
    borde = set(np.unique(np.concatenate([lab[0, :], lab[:, 0], lab[:, -1]]))) - {0}
    bg = np.isin(lab, list(borde))
    dist_in = ndi.distance_transform_edt(~bg)
    nucleo = dist_in >= 3
    idx = ndi.distance_transform_edt(~nucleo, return_distances=False, return_indices=True)
    F = rgb[idx[0], idx[1]]
    Wt = np.array([255, 255, 255], np.float32)
    banda = (~bg) & (dist_in < 3)
    alpha = np.ones((H, W), np.float32); alpha[bg] = 0
    d = F - Wt
    a = np.clip(((rgb-Wt)*d).sum(axis=2)/((d*d).sum(axis=2)+1e-6), 0, 1)
    alpha[banda] = a[banda]
    out = rgb.copy()
    m = banda & (alpha > 0.04)
    out[m] = np.clip((rgb[m]-(1-alpha[m, None])*Wt)/alpha[m, None], 0, 255)
    return np.dstack([out, alpha*255]).astype(np.uint8)


def remera(H, W, head):
    """Remera blanca con escote redondo (sombreado suave) + cuello extendido bajo ella + pelo que queda por delante."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    tee_a = pmask(TEE_L + NECK[1:] + TEE_R + [(275, 330)], H, W)
    base = np.array([248, 249, 251], np.float32); frio = np.array([216, 224, 235], np.float32)
    t = np.clip(np.clip((xx-125)/150, 0, 1)*0.5 + np.clip((yy-255)/80, 0, 1)*0.5, 0, 1)[..., None]
    rgb = base*(1-t) + frio*t
    # volumen: borde exterior un poco más oscuro (hombros redondeados) y luz suave arriba a la izquierda del hombro derecho
    inner = ndi.distance_transform_edt(tee_a > 0.5)
    rim = np.exp(-(inner/9.0)**2)*0.35*tee_a
    rgb = rgb*(1-rim[..., None]) + np.array([206, 214, 227], np.float32)*rim[..., None]
    luz = np.exp(-(((xx-214)/26)**2 + ((yy-236)/14)**2))*0.55*tee_a
    rgb = rgb*(1-luz[..., None]) + np.array([255, 255, 255], np.float32)*luz[..., None]
    # pliegues suaves
    for pts, w, al in (([(136, 252), (128, 272), (112, 296), (100, 322)], 3.0, .20), ([(176, 246), (190, 270), (206, 296), (216, 322)], 3.4, .20), ([(236, 240), (240, 262), (238, 290)], 2.6, .14)):
        f = np.zeros((H, W), np.uint8); cv2.polylines(f, [np.round(np.array(pts)).astype(np.int32)], False, 255, 2, cv2.LINE_AA)
        f = ndi.gaussian_filter(f.astype(np.float32)/255, w)*al*3.2
        rgb = rgb*(1-np.clip(f, 0, 1)[..., None]*tee_a[..., None]) + np.array([192, 201, 216], np.float32)*(np.clip(f, 0, 1)*tee_a)[..., None]
    # sombra del cuello sobre la remera, y cuello (banda + filo claro + línea inferior)
    nl = np.zeros((H, W), np.uint8); cv2.polylines(nl, [np.round(np.array(NECK)).astype(np.int32)], False, 255, 1)
    dist = ndi.distance_transform_edt(nl == 0)
    sh = np.exp(-(dist/7.0)**2)*0.22*tee_a
    rgb = rgb*(1-sh[..., None]) + np.array([172, 136, 124], np.float32)*sh[..., None]
    band = ndi.gaussian_filter(((dist < 3.2) & (tee_a > 0.5)).astype(np.float32), 0.6)*0.55
    rgb = rgb*(1-band[..., None]) + np.array([232, 234, 239], np.float32)*band[..., None]
    edge = np.exp(-((dist-0.6)/0.9)**2)*tee_a*0.7
    rgb = rgb*(1-edge[..., None]) + np.array([255, 251, 243], np.float32)*edge[..., None]
    rib = np.exp(-((dist-3.6)/0.8)**2)*tee_a*0.35
    rgb = rgb*(1-rib[..., None]) + np.array([205, 210, 220], np.float32)*rib[..., None]
    tee = np.dstack([np.clip(rgb, 0, 255), tee_a*255]).astype(np.uint8)
    # cuello extendido por debajo del escote (para que al mover la cabeza no se abra un hueco). Se arranca 3 px arriba del escote con el color del cuello
    # promediado en tres filas y suavizado a lo ancho (copiar un solo píxel por columna dejaba rayas verticales), y nunca se pisa un píxel que ya estaba
    ext = head.copy()
    cols = np.arange(127, 185)
    yl_c = np.interp(cols, [p[0] for p in NECK], [p[1] for p in NECK])
    mues = np.zeros((len(cols), 3), np.float32)
    for i, x in enumerate(cols):
        y0 = int(round(yl_c[i]))-8
        mues[i] = head[y0:y0+3, x, :3].reshape(-1, 3).mean(0)
    mues = ndi.gaussian_filter1d(mues, 3, axis=0, mode='nearest')
    for i, x in enumerate(cols):
        y0 = int(round(yl_c[i]))-3
        if head[y0, x, 3] <= 200: continue
        for y in range(y0+1, 268):
            if ext[y, x, 3] < 250:
                ext[y, x, :3] = np.clip(mues[i]*(1-0.12*min(1, (y-y0)/18)), 0, 255); ext[y, x, 3] = 255
    # pelo que queda por delante de la remera: lo que ya estaba sobre ella en la foto, más un margen de 12 px por si al mover la cabeza se corre
    # (el cuello no entra: tiene que quedar detrás del escote)
    zona = ndi.binary_dilation(tee_a > 0.001, iterations=12) & (yy >= 190)
    xx_i = np.arange(W)[None, :]
    zona[(xx_i >= 127) & (xx_i < 185) & (yy >= 215)] = False
    hair_front = ext.copy()
    solo_opacos = (ext[..., 3] >= 250) | (tee_a > 0.001)             # en el margen solo se repiten los píxeles enteros: el borde suave del pelo no se duplica
    hair_front[..., 3] = np.where(zona & solo_opacos, ext[..., 3], 0)
    # sombra suave del pelo sobre la remera (quedó pintada en la remera: la cabeza se mueve poco, la sombra es difusa y no se nota el desfasaje)
    hf = hair_front[..., 3].astype(np.float32)/255
    sombra = ndi.gaussian_filter(np.roll(np.roll(hf, 3, axis=0), 2, axis=1), 3.2)*0.34*tee_a*(1-hf)
    rgb_t = tee[..., :3].astype(np.float32)
    tee[..., :3] = np.clip(rgb_t*(1-sombra[..., None]) + np.array([150, 118, 112], np.float32)*sombra[..., None], 0, 255).astype(np.uint8)
    return tee, ext, hair_front, tee_a


def piel_sin_boca(rgb, hole, box):
    """Piel lisa para el hueco de la boca: cada canal se rellena resolviendo la ecuación de Laplace con los píxeles que rodean al hueco
    (el promedio suave de los bordes: sin costuras, sin manchas de color como las que deja el relleno biarmónico)."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve
    x0, y0, x1, y1 = box
    sub = rgb[y0:y1, x0:x1].astype(np.float64); mk = hole[y0:y1, x0:x1]
    ys, xs = np.where(mk); n = len(ys)
    idx = -np.ones(mk.shape, int); idx[ys, xs] = np.arange(n)
    A = sparse.lil_matrix((n, n)); B = np.zeros((n, 3))
    for k, (y, x) in enumerate(zip(ys, xs)):
        A[k, k] = 4
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            yy, xx = y+dy, x+dx
            if mk[yy, xx]: A[k, idx[yy, xx]] = -1
            else: B[k] += sub[yy, xx]
    A = A.tocsr(); out = sub.copy()
    for c in range(3): out[ys, xs, c] = spsolve(A, B[:, c])
    res = rgb.copy(); res[y0:y1, x0:x1] = np.clip(out, 0, 255); return res


def capas_de_la_cara(ph, head):
    """Cejas y boca como capas sueltas; devuelve la cabeza con el hueco rellenado y las capas desmezcladas (identidad en neutral)."""
    H, W = ph.shape[:2]
    L = 0.3*ph[..., 0] + 0.59*ph[..., 1] + 0.11*ph[..., 2]
    base = head[..., :3].copy()
    sprites, holes = {}, {}
    from skimage.restoration import inpaint_biharmonic
    def inpaint(rgb, mask, box):
        x0, y0, x1, y1 = box
        sub = rgb[y0:y1, x0:x1]/255.0; mk = mask[y0:y1, x0:x1]
        o = inpaint_biharmonic(sub, mk, channel_axis=-1)
        res = rgb.copy(); res[y0:y1, x0:x1] = np.where(mk[..., None], o*255.0, rgb[y0:y1, x0:x1]); return res
    for nm, (gx0, gy0, gx1, gy1), box in (('browL', (106, 113, 140, 124), (98, 104, 146, 132)), ('browR', (156, 109, 201, 124), (150, 102, 208, 130))):
        gate = np.zeros((H, W), bool); gate[gy0:gy1, gx0:gx1] = True
        core = gate & (L < 50)
        reg = ndi.binary_dilation(core, iterations=2) & gate
        hole = ndi.binary_dilation(core, iterations=3); holes[nm] = hole
        base = inpaint(base, hole, box)
        Lb = 0.3*base[..., 0] + 0.59*base[..., 1] + 0.11*base[..., 2]
        sprites[nm] = np.clip((Lb-L)/np.maximum(Lb-8, 1), 0, 1)*reg
    xs = np.arange(W)[None, :].repeat(H, 0).astype(np.float32)
    sprites['browL'] *= np.clip((xs-105.5)/3.5, 0, 1)                   # la punta externa se funde con el pelo
    m_core = ndi.binary_dilation(pmask(MOUTH, H, W) > 0.5, iterations=1)
    ys_c, xs_c = np.where(m_core)
    tope = np.full(W, np.nan)
    for x in np.unique(xs_c): tope[x] = ys_c[xs_c == x].min()
    cols = np.arange(W); ok = ~np.isnan(tope)
    tope = np.interp(cols, cols[ok], tope[ok])                          # fuera del ancho de la boca se usa el valor del borde
    hole = ndi.binary_dilation(m_core, iterations=3) & (np.arange(H)[:, None] >= tope[None, :])
    holes['mouth'] = hole
    base = piel_sin_boca(base, hole, (104, 160, 196, 206))
    # la boca es lo que se ve distinto de la piel lisa que quedó debajo, dentro del contorno trazado: así el sprite no trae piel de más ni restos tenues
    # (que al correr o achicar la boca quedarían como rayitas de otro color)
    dev = np.abs(ph-base).max(axis=2)
    ramp = np.clip(ndi.distance_transform_edt(m_core)/2.0, 0, 1)
    dev_s = ndi.gaussian_filter(dev, 0.5)
    sprites['mouth'] = np.maximum(ramp*np.clip((dev_s-7)/16.0, 0, 1), np.clip((dev_s-18)/8.0, 0, 1))      # lo muy distinto entra siempre, esté o no dentro del contorno
    def desmezclar(a, hole, compuerta=False):
        lo = np.zeros_like(a)
        for c in range(3):
            b = base[..., c]; p = ph[..., c]
            lo = np.maximum(lo, np.maximum(np.where(p < b, 1-p/np.maximum(b, 1e-3), 0), np.where(p > b, (p-b)/np.maximum(255-b, 1e-3), 0)))
        a = np.where(hole & ((a > 0) | (not compuerta)), np.maximum(a, np.minimum(lo, 1.0)), 0*a)
        S = np.clip(np.where(a[..., None] > 0.02, (ph-(1-a[..., None])*base)/np.maximum(a[..., None], 0.02), ph), 0, 255)
        return np.dstack([S, a*255]).astype(np.uint8)
    spr = {k: desmezclar(v, holes[k], compuerta=(k == 'mouth')) for k, v in sprites.items()}
    head_base = np.dstack([base, head[..., 3]]).astype(np.uint8)
    # párpados: piel con degradé (sombra de arriba -> piel clara de abajo), del color de la piel que rodea a cada ojo en la foto. NO se toca head_base:
    # en reposo el ojo es el de la foto; el parche solo se dibuja cuando el ojo se cierra (parpadeo, guiño, ojos felices).
    Lf = 0.3*ph[..., 0] + 0.59*ph[..., 1] + 0.11*ph[..., 2]
    piel = (ph[..., 0]-ph[..., 1] > 18) & (ph[..., 0]-ph[..., 2] > 40) & (Lf > 120) & (ph[..., 0] > 170)
    yy, _ = np.mgrid[0:H, 0:W].astype(np.float32)
    for nm, poly in (('lidL', EYE_L), ('lidR', EYE_R)):
        m = pmask(poly, H, W) > 0.5
        fuera = ndi.distance_transform_edt(~m)
        anillo = (fuera > 2) & (fuera < 9) & piel
        cy = np.mean([q[1] for q in poly]); ys = np.array([q[1] for q in poly])
        arriba = ph[anillo & (yy < cy)].mean(0) if (anillo & (yy < cy)).sum() > 20 else ph[anillo].mean(0)*0.85
        abajo = ph[anillo & (yy >= cy)].mean(0)
        c_top = arriba*0.78; c_mid = arriba*0.97; c_bot = abajo*0.98
        t = np.clip((yy-ys.min())/(ys.max()-ys.min()), 0, 1)[..., None]
        lleno = np.where(t < 0.45, c_top*(1-t/0.45) + c_mid*(t/0.45), c_mid*(1-(t-0.45)/0.55) + c_bot*((t-0.45)/0.55))
        # pliegue del párpado (una línea suave y oscura a un tercio del alto) y sombra en los costados, para que no quede un parche liso
        xs_ = np.array([q[0] for q in poly]); xn = ((np.mgrid[0:H, 0:W][1]-xs_.mean())/((xs_.max()-xs_.min())/2))[..., None]
        pliegue = np.exp(-(((t-0.3)/0.07)**2))*0.16
        lleno = lleno*(1-pliegue) + np.array([120, 66, 50], np.float32)*pliegue
        lleno = lleno*(1-0.16*np.clip(xn**2, 0, 1.4))
        alfa = ndi.gaussian_filter(pmask_grow(poly, H, W, 1.1), 0.6)
        spr[nm] = np.dstack([np.clip(lleno, 0, 255), alfa*255]).astype(np.uint8)
    return head_base, spr, base


def cajas(a, margen=2):
    ys, xs = np.where(a[..., 3] > 0)
    return int(xs.min())-margen, int(ys.min())-margen, int(xs.max())+1+margen, int(ys.max())+1+margen


def empacar(capas, ancho_max=480, sep=4):
    """Estantes simples; devuelve el atlas y {nombre: dict(sx,sy,sw,sh,dx,dy)}. Cada capa arranca en un múltiplo de 4 y deja 4 px libres alrededor: así,
    al achicar el atlas a la mitad y al cuarto (caras chicas), una capa no se mezcla con la de al lado."""
    alinear = lambda v: -(-v//4)*4
    items = []
    for nombre, img in capas:
        x0, y0, x1, y1 = cajas(img)
        x0 = max(0, x0); y0 = max(0, y0); x1 = min(img.shape[1], x1); y1 = min(img.shape[0], y1)
        items.append((nombre, img[y0:y1, x0:x1], x0, y0))
    items.sort(key=lambda t: -t[1].shape[0])
    x = y = fila_h = 0; pos = {}; ancho = 0
    for nombre, im, dx, dy in items:
        h, w = im.shape[:2]
        if x+w > ancho_max: x = 0; y = alinear(y+fila_h+sep); fila_h = 0
        pos[nombre] = dict(sx=x, sy=y, sw=w, sh=h, dx=dx, dy=dy); ancho = max(ancho, x+w); x = alinear(x+w+sep); fila_h = max(fila_h, h)
    atlas = np.zeros((alinear(y+fila_h), alinear(ancho), 4), np.uint8)
    for nombre, im, dx, dy in items:
        p = pos[nombre]; atlas[p['sy']:p['sy']+p['sh'], p['sx']:p['sx']+p['sw']] = im
    return atlas, pos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--foto', required=True)
    ap.add_argument('--salida', default=str(RAIZ/'backend'/'app'/'static'))
    ap.add_argument('--html', default=str(RAIZ/'backend'/'app'/'static'/'index.html'))
    ap.add_argument('--version', default='1')
    a = ap.parse_args()
    ph = np.array(Image.open(a.foto).convert('RGB')).astype(np.float32)
    H, W = ph.shape[:2]
    if (H, W) != (320, 320): sys.exit(f'La foto de referencia debe ser de 320x320 (esta es {W}x{H}).')
    rgba = recorte(ph)
    body = pmask(EDGE+[(320, 330), (0, 330)], H, W)                  # borde suave: sin escalones donde el pelo se corta contra el cuerpo
    head = rgba.copy(); head[..., 3] = np.round(head[..., 3]*(1-body)).astype(np.uint8)
    tee, head, hair_front, _ = remera(H, W, head)
    head_base, spr, _ = capas_de_la_cara(ph, head.astype(np.float32))
    capas = [('head', head_base), ('hairF', hair_front), ('tee', tee), ('browL', spr['browL']), ('browR', spr['browR']), ('mouth', spr['mouth']), ('lidL', spr['lidL']), ('lidR', spr['lidR'])]
    atlas, pos = empacar(capas)
    out = Path(a.salida)/'lexa_capas.png'
    Image.fromarray(atlas).save(out, optimize=True)
    print('atlas', atlas.shape[1], 'x', atlas.shape[0], 'px,', round(out.stat().st_size/1024), 'KB ->', out)
    datos = dict(v=a.version, W=W, H=H, capas=pos, ojoL=[list(p) for p in EYE_L], ojoR=[list(p) for p in EYE_R])
    bloque = '/*LX_ATLAS:inicio (lo escribe scripts/lexa_avatar/preparar_capas.py)*/\nconst LX_ATLAS = ' + json.dumps(datos, separators=(',', ':')) + ';\n/*LX_ATLAS:fin*/'
    html = Path(a.html)
    if html.exists():
        s = html.read_text(encoding='utf-8')
        if 'LX_ATLAS:inicio' in s:
            s = re.sub(r'/\*LX_ATLAS:inicio.*?LX_ATLAS:fin\*/', lambda m: bloque, s, flags=re.S); html.write_text(s, encoding='utf-8'); print('index.html actualizado')
        else:
            print('index.html no tiene todavía el bloque LX_ATLAS; pegalo a mano:\n'+bloque)
    else:
        print('(no hay index.html en esa ruta; bloque para pegar:)\n'+bloque)
    # verificación: en neutral las capas reproducen la foto
    def over(dst, src):
        al = src[..., 3:4].astype(np.float32)/255.0; return dst*(1-al) + src[..., :3].astype(np.float32)*al
    c = over(np.full((H, W, 3), 255, np.float32), head_base)
    for k in ('browL', 'browR', 'mouth'): c = over(c, spr[k])
    cara = np.zeros((H, W), bool); cara[60:208, 95:215] = True
    d = np.abs(c-ph).max(axis=2)
    print('diferencia contra la foto en la cara: máx', round(float(d[cara].max()), 2), '/255, media', round(float(d[cara].mean()), 3))


if __name__ == '__main__':
    main()
