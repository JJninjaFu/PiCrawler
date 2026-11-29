"""Tessellate every Part::Feature of an unzipped FreeCAD .FCStd (run from that
folder) into OUTDIR/parts.json + one .npz per part.

Needs OpenCascade bindings: pip install cadquery-ocp numpy
Usage: unzip PiCrawler.FCStd -d fc && cd fc && python tessellate_fcstd.py 0.3 ../tess
Then:  python build_model.py ../tess ../../picrawler-model.bin"""
import json, re, struct, sys, os
import numpy as np
from OCP.BRepTools import BRepTools
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.TopoDS import TopoDS_Shape, TopoDS
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib

DEFL = float(sys.argv[1]) if len(sys.argv) > 1 else 0.25
OUT = sys.argv[2]
os.makedirs(OUT, exist_ok=True)
d = open('Document.xml').read()
g = open('GuiDocument.xml').read()
types = dict((n, t) for t, n in re.findall(r'<Object type="([^"]+)" name="([^"]+)"', d))
blocks = re.findall(r'<Object name="([^"]+)"[^>]*>\s*<Properties[^>]*>(.*?)</Properties>', d, re.S)


def gui_props(name):
    i = g.find(f'<ViewProvider name="{name}"')
    if i < 0: return {}
    j = g.find('</ViewProvider>', i)
    s = g[i:j]
    vis = re.search(r'name="Visibility".*?value="(\w+)"', s, re.S)
    app = re.search(r'ShapeAppearance" [^>]*>\s*<MaterialList file="([^"]+)"', s)
    return {'vis': vis.group(1) == 'true' if vis else True, 'app': app.group(1) if app else None}


def read_app(fn):
    b = open(fn, 'rb').read()
    n = struct.unpack('<I', b[:4])[0]
    cols, o = [], 4
    for k in range(n):
        amb, dif, spe, emi = struct.unpack('<IIII', b[o:o + 16]); o += 16
        shin, tr = struct.unpack('<ff', b[o:o + 8]); o += 8
        cols.append(((dif >> 24) & 255, (dif >> 16) & 255, (dif >> 8) & 255, round(tr, 3)))
    return cols


parts = []
for n, p in blocks:
    if types.get(n) != 'Part::Feature': continue
    gp = gui_props(n)
    lab = re.search(r'name="Label".*?value="([^"]*)"', p, re.S).group(1)
    lab = re.sub(r'\\X2\\([0-9a-fA-F]+)\\X0\\', lambda m: bytes.fromhex(m.group(1)).decode('utf-16-be'), lab)
    brp = re.search(r'file="([^"]+\.brp)"', p).group(1)
    cols = read_app(gp['app']) if gp.get('app') and os.path.exists(gp['app']) else [(200, 200, 200, 0)]
    shape = TopoDS_Shape()
    BRepTools.Read_s(shape, brp, BRep_Builder())
    screw = bool(re.match(r'(M\d|m\d|拉铆)', lab))
    big = os.path.getsize(brp) > 5000000
    d_, a_ = (1.2, 1.3) if screw else (1.0, 1.0) if big else (DEFL, 0.5)
    BRepMesh_IncrementalMesh(shape, d_, False, a_, True)
    pos, nfaces, fcol = [], 0, []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        f = TopoDS.Face_s(exp.Current()); loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        c = cols[nfaces] if len(cols) > 1 and nfaces < len(cols) else cols[0]
        if tri is not None:
            tr = loc.Transformation()
            P = []
            for i in range(1, tri.NbNodes() + 1):
                q = tri.Node(i).Transformed(tr); P.append((q.X(), q.Y(), q.Z()))
            P = np.array(P)
            rev = f.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbTriangles() + 1):
                a, b_, c_ = tri.Triangle(i).Get()
                if rev: b_, c_ = c_, b_
                pos.append(P[[a - 1, b_ - 1, c_ - 1]]); fcol.append(c[:3])
        nfaces += 1; exp.Next()
    pos = np.array(pos, dtype=np.float32).reshape(-1, 3)
    np.savez_compressed(f'{OUT}/{n}.npz', pos=pos, col=np.array(fcol, dtype=np.uint8))
    bb = (pos.min(0).tolist(), pos.max(0).tolist()) if len(pos) else None
    plc = re.search(r'name="Placement".*?<PropertyPlacement ([^/]*)/>', p, re.S).group(1)
    parts.append({'name': n, 'label': lab, 'vis': gp.get('vis', True), 'tris': len(pos) // 3, 'faces': nfaces,
                  'ncol': len(cols), 'col': cols[0], 'bb': bb, 'plc': plc})
    print(n, lab, gp.get('vis'), len(pos) // 3, 'cols', len(cols), cols[0], file=sys.stderr)
json.dump(parts, open(f'{OUT}/parts.json', 'w'), indent=1, ensure_ascii=False)
