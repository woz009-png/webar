"""
Готує модель для режиму «Без маркера» (Quick Look на iPhone / AR на Android):
додає дві віртуальні віхи — червону A і синю B — у двох точках на рівні землі,
і робить аркуш A4 з QR-кодом та розмірами для кілків.

На ділянці: ставите два реальні кілки, в AR суміщаєте червону віху з кілком A
(перетягуванням) і синю — з кілком B (поворотом двома пальцями).

  pip install pygltflib numpy qrcode pillow
  python add_ar_helpers.py sites/pikivets/house.glb --page https://USER.github.io/webar/ --name "Будинок Піківець"

Точки за замовчуванням — два нижні кути плану (лівий і правий) по контуру
стін/фундаменту (звіси даху не враховуються). Свої точки — у метрах плану Revit
відносно внутрішнього початку координат:  --a X Y  --b X Y
Інші пари кутів: --corners bottom | top | left | right
"""
import argparse, json, math, os, struct, sys, urllib.parse
import numpy as np
from pygltflib import (GLTF2, Accessor, BufferView, Material, Mesh, Node, Primitive, Attributes,
                       PbrMetallicRoughness)

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
HELPER = "AR_HELPER"   # з цього префікса сторінка розуміє, що це не будинок (прозорість не застосовується)


# ---------- читання геометрії ----------
def node_matrix(n):
    if n.matrix:
        return np.array(n.matrix, float).reshape(4, 4).T
    T = np.eye(4); R = np.eye(4); S = np.eye(4)
    if n.translation: T[:3, 3] = n.translation
    if n.rotation:
        x, y, z, w = n.rotation
        R[:3, :3] = [[1 - 2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                     [2*(x*y+z*w), 1 - 2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1 - 2*(x*x+y*y)]]
    if n.scale: S[0, 0], S[1, 1], S[2, 2] = n.scale
    return T @ R @ S


def read_acc(g, blob, i):
    acc = g.accessors[i]; bv = g.bufferViews[acc.bufferView]
    dt = np.dtype(COMP[acc.componentType]); nc = NCOMP[acc.type]
    start = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    stride = bv.byteStride or dt.itemsize * nc
    raw = np.frombuffer(blob, np.uint8, count=stride*(acc.count-1) + dt.itemsize*nc, offset=start)
    rows = np.lib.stride_tricks.as_strided(raw, (acc.count, dt.itemsize*nc), (stride, 1))
    return np.ascontiguousarray(rows).view(dt).reshape(acc.count, nc).astype(float)


def world_vertices(g, blob):
    out = []
    def walk(i, M):
        n = g.nodes[i]; W = M @ node_matrix(n)
        if n.mesh is not None:
            for p in g.meshes[n.mesh].primitives:
                if p.attributes.POSITION is None: continue
                v = read_acc(g, blob, p.attributes.POSITION)
                out.append((np.c_[v, np.ones(len(v))] @ W.T)[:, :3])
        for c in n.children or []: walk(c, W)
    for r in g.scenes[g.scene or 0].nodes: walk(r, np.eye(4))
    if not out: sys.exit("У моделі немає геометрії")
    return np.vstack(out)


# ---------- геометрія віх ----------
def ring(cx, cz, y, r_in, r_out, seg=64):
    v, f = [], []
    for k in range(seg):
        a = 2 * math.pi * k / seg
        v += [(cx + r_in*math.cos(a), y, cz + r_in*math.sin(a)), (cx + r_out*math.cos(a), y, cz + r_out*math.sin(a))]
    for k in range(seg):
        i0, o0, i1, o1 = 2*k, 2*k+1, (2*k+2) % (2*seg), (2*k+3) % (2*seg)
        f += [(i0, o0, o1), (i0, o1, i1), (i0, o1, o0), (i0, i1, o1)]  # дві сторони
    return v, f


def box(cx, cy, cz, sx, sy, sz):
    xs, ys, zs = (cx-sx/2, cx+sx/2), (cy-sy/2, cy+sy/2), (cz-sz/2, cz+sz/2)
    v = [(x, y, z) for x in xs for y in ys for z in zs]
    f = [(0,1,3),(0,3,2),(4,6,7),(4,7,5),(0,4,5),(0,5,1),(2,3,7),(2,7,6),(0,2,6),(0,6,4),(1,5,7),(1,7,3)]
    return v, f


def merge(parts):
    V, F = [], []
    for v, f in parts:
        o = len(V); V += v; F += [(a+o, b+o, c+o) for a, b, c in f]
    return np.array(V, np.float32), np.array(F, np.uint32)


def stake(x, z, y0):
    return merge([ring(x, z, y0 + 0.01, 0.30, 0.42), ring(x, z, y0 + 0.012, 0.0, 0.06),
                  box(x, y0 + 0.75, z, 0.08, 1.5, 0.08), box(x, y0 + 1.5, z, 0.22, 0.22, 0.22)])


# ---------- запис у glTF ----------
def append_mesh(g, blob, V, F, name, rgb):
    def add(data, target):
        nonlocal blob
        pad = (-len(blob)) % 4; blob += b"\0" * pad
        off = len(blob); blob += data
        g.bufferViews.append(BufferView(buffer=0, byteOffset=off, byteLength=len(data), target=target))
        return len(g.bufferViews) - 1
    bv_v = add(V.tobytes(), 34962); bv_i = add(F.astype(np.uint32).tobytes(), 34963)
    g.accessors.append(Accessor(bufferView=bv_v, componentType=5126, count=len(V), type="VEC3",
                                min=V.min(0).tolist(), max=V.max(0).tolist()))
    a_v = len(g.accessors) - 1
    g.accessors.append(Accessor(bufferView=bv_i, componentType=5125, count=F.size, type="SCALAR"))
    a_i = len(g.accessors) - 1
    g.materials.append(Material(name=name, doubleSided=True,
                                pbrMetallicRoughness=PbrMetallicRoughness(baseColorFactor=[*rgb, 1.0],
                                                                          metallicFactor=0.0, roughnessFactor=0.8),
                                emissiveFactor=[c * 0.8 for c in rgb]))
    g.meshes.append(Mesh(name=name, primitives=[Primitive(attributes=Attributes(POSITION=a_v), indices=a_i,
                                                          material=len(g.materials) - 1)]))
    g.nodes.append(Node(name=name, mesh=len(g.meshes) - 1))
    g.scenes[g.scene or 0].nodes.append(len(g.nodes) - 1)
    return blob


# ---------- аркуш ----------
def make_sheet(path, url, name, dist, a_txt, b_txt):
    import qrcode
    from PIL import Image, ImageDraw, ImageFont
    DPI = 300; mm = lambda v: round(v / 25.4 * DPI)
    fonts = ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
             "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]
    def font(px):
        for p in fonts:
            if os.path.exists(p): return ImageFont.truetype(p, px)
        return ImageFont.load_default(size=px)
    W, H = mm(210), mm(297)
    pg = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(pg)
    d.text((mm(15), mm(15)), name, fill="black", font=font(mm(8)))
    d.text((mm(15), mm(27)), "Будинок у реальному розмірі — AR без встановлення додатків", fill="black", font=font(mm(4)))
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=1, box_size=1)
    qr.add_data(url); qr.make(fit=True)
    q = qr.make_image().convert("RGB").resize((mm(90), mm(90)), Image.NEAREST)
    pg.paste(q, ((W - q.width) // 2, mm(40)))
    y = mm(140)
    lines = [
        ("Підготовка ділянки", mm(5.5), "black"),
        (f"Кілок A (червоний) — {a_txt}", mm(4.2), (200, 30, 30)),
        (f"Кілок B (синій) — {b_txt}", mm(4.2), (30, 70, 200)),
        ("Кути — зовнішні кути стін/фундаменту, без звісів даху.", mm(3.6), (90, 90, 90)),
        (f"Відстань між кілками A і B: {dist:.2f} м", mm(4.6), "black"),
        ("", mm(3), "black"),
        ("Перегляд", mm(5.5), "black"),
        ("1. Відскануйте QR камерою телефона й відкрийте посилання.", mm(3.9), "black"),
        ("2. Натисніть «Дивитися на ділянці».", mm(3.9), "black"),
        ("3. Наведіть телефон на землю й повільно поводіть ним.", mm(3.9), "black"),
        ("4. Перетягніть будинок пальцем, щоб ЧЕРВОНА віха стала на кілок A.", mm(3.9), "black"),
        ("5. Двома пальцями поверніть, щоб СИНЯ віха стала на кілок B.", mm(3.9), "black"),
        ("6. Обходьте будинок. Якщо він «з'їхав» — поправте біля кілка A.", mm(3.9), "black"),
        ("", mm(3), "black"),
        ("Порада: на iPhone з LiDAR (Pro) будинок стоїть найстабільніше.", mm(3.4), (90, 90, 90)),
    ]
    for t, sz, col in lines:
        d.text((mm(15), y), t, fill=col, font=font(sz)); y += sz + mm(3)
    pg.save(path, "PDF", resolution=DPI)


# ---------- головне ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("--page", required=True, help="Адреса сайту, напр. https://USER.github.io/webar/")
    ap.add_argument("--name", required=True)
    ap.add_argument("--corners", choices=["bottom", "top", "left", "right"], default="bottom")
    ap.add_argument("--a", type=float, nargs=2, metavar=("X", "Y"), help="Точка A, м у плані Revit")
    ap.add_argument("--b", type=float, nargs=2, metavar=("X", "Y"), help="Точка B, м у плані Revit")
    ap.add_argument("--footprint-h", type=float, default=0.6, help="Висота шару для контуру будинку, м")
    a = ap.parse_args()

    g = GLTF2().load(a.glb)
    blob = g.binary_blob()
    if blob is None: sys.exit("Потрібен .glb")
    if g.extensionsUsed and any("draco" in e.lower() or "meshopt" in e.lower() for e in g.extensionsUsed):
        sys.exit("Модель стиснута (Draco/Meshopt) — експортуйте без стиснення")
    if any(n.name and n.name.startswith(HELPER) for n in g.nodes):
        sys.exit("Віхи вже додані — беріть початковий house.glb")

    V = world_vertices(g, blob)
    y0 = V[:, 1].min()
    low = V[V[:, 1] < y0 + a.footprint_h]          # контур по стінах/фундаменту, без звісів даху
    if len(low) < 4: low = V
    x0, x1 = low[:, 0].min(), low[:, 0].max()
    z0, z1 = low[:, 2].min(), low[:, 2].max()       # -Z = «верх плану» Revit

    if a.a and a.b:
        A = (a.a[0], -a.a[1]); B = (a.b[0], -a.b[1])   # Revit (X, Y) → glTF (X, -Z)
        a_txt = f"точка X={a.a[0]:.2f}, Y={a.a[1]:.2f} м (Revit)"
        b_txt = f"точка X={a.b[0]:.2f}, Y={a.b[1]:.2f} м (Revit)"
    else:
        pairs = {
            "bottom": ((x0, z1), (x1, z1), "лівий нижній кут плану", "правий нижній кут плану"),
            "top":    ((x0, z0), (x1, z0), "лівий верхній кут плану", "правий верхній кут плану"),
            "left":   ((x0, z1), (x0, z0), "лівий нижній кут плану", "лівий верхній кут плану"),
            "right":  ((x1, z1), (x1, z0), "правий нижній кут плану", "правий верхній кут плану"),
        }
        A, B, a_txt, b_txt = pairs[a.corners]
    dist = math.hypot(B[0] - A[0], B[1] - A[1])
    if dist < 1: sys.exit("Точки A і B надто близько")

    VA, FA = stake(A[0], A[1], y0); VB, FB = stake(B[0], B[1], y0)
    blob = append_mesh(g, blob, VA, FA, HELPER + "_A", [0.9, 0.1, 0.1])
    blob = append_mesh(g, blob, VB, FB, HELPER + "_B", [0.1, 0.3, 0.95])
    g.buffers[0].byteLength = len(blob)
    g.set_binary_blob(blob)

    out_glb = a.glb[:-4] + "_ar.glb"
    g.save_binary(out_glb)

    # адреса сторінки: модель відносно сайту, якщо glb лежить у його папці
    rel = out_glb.replace("\\", "/")
    url = a.page.rstrip("/") + "/ar.html?" + urllib.parse.urlencode({"m": rel, "n": a.name})
    sheet = os.path.join(os.path.dirname(out_glb) or ".", "sheet_ar.pdf")
    make_sheet(sheet, url, a.name, dist, a_txt, b_txt)

    size = V.max(0) - V.min(0)
    print(f"Габарити моделі: {size[0]:.2f} × {size[2]:.2f} м у плані, висота {size[1]:.2f} м")
    print(f"Віхи: A={a_txt}; B={b_txt}; відстань A–B = {dist:.2f} м")
    print("Збережено:", out_glb, "і", sheet)
    print("Посилання в QR:", url)


if __name__ == "__main__":
    main()
