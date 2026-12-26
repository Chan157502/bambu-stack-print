"""Read geometry only. Model space is millimetres. Never execute embedded print jobs."""
from pathlib import Path
import math
import posixpath
import struct
import zipfile
import xml.etree.ElementTree as ET
import numpy as np
import manifold3d as md
from shapely import Polygon
from shapely.affinity import rotate, translate

DT = np.dtype([('normal', '<f4', 3), ('xyz', '<f4', (3, 3)), ('attr', '<u2')])


def triangles(obj):
    m = obj.to_mesh64()
    return m.vert_properties[m.tri_verts, :3]


def from_faces(q):
    q = np.asarray(q, float).reshape(-1, 3, 3)
    if not q.size or not np.isfinite(q).all():
        raise ValueError('Empty mesh or non-finite coordinates')
    if np.einsum('ij,ij->', q[:, 0], np.cross(q[:, 1], q[:, 2])) < 0:
        q = q[:, ::-1]
    p, f = np.unique(q.reshape(-1, 3).round(6), axis=0, return_inverse=True)
    f = f.reshape(-1, 3)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 0] != f[:, 2]) & (f[:, 1] != f[:, 2])]
    obj = md.Manifold(md.Mesh64(p, f.astype(np.uint64)))
    if obj.is_empty() or obj.status() != md.Error.NoError or obj.volume() <= 0:
        raise ValueError(f'Open, degenerate or non-manifold mesh: {obj.status()}')
    return obj


def save_stl(path, obj):
    q = triangles(obj)
    arr = np.zeros(len(q), dtype=DT)
    arr['xyz'] = q
    v = arr['xyz'].astype(float)
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    lengths = np.linalg.norm(n, axis=1)
    if lengths.min() <= 0:
        raise ValueError('Loss of triangle precision at STL export')
    arr['normal'] = n / lengths[:, None]
    path.write_bytes(b'bambu-stack-print, mm'.ljust(80) + struct.pack('<I', len(v)) + arr.tobytes())
    if abs(from_faces(v).volume() - obj.volume()) > max(.02, obj.volume() * 1e-5):
        raise ValueError('Volume mismatch at STL export')


def step(path):
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError(f'Cannot transfer {path.name}')
    root = reader.OneShape()
    bodies = TopExp_Explorer(root, TopAbs_SOLID)
    if not bodies.More() or TopExp_Explorer(root, TopAbs_FACE, TopAbs_SOLID).More():
        raise ValueError('Expected closed STEP solids without free sheets')
    while bodies.More():
        body = bodies.Current()
        if not BRepCheck_Analyzer(body).IsValid():
            raise ValueError('Invalid STEP solid')
        BRepMesh_IncrementalMesh(body, .012, False, .075, True)
        faces = TopExp_Explorer(body, TopAbs_FACE)
        blocks = []
        while faces.More():
            cast = getattr(TopoDS, 'Face_s', None) or TopoDS.Face
            face = cast(faces.Current())
            loc = TopLoc_Location()
            mesh = BRep_Tool.Triangulation_s(face, loc)
            tr = loc.Transformation()
            p = np.array([mesh.Node(i+1).Transformed(tr).Coord() for i in range(mesh.NbNodes())])
            ix = np.array([mesh.Triangle(i+1).Get() for i in range(mesh.NbTriangles())]) - 1
            blocks.append(p[ix[:, ::-1] if face.Orientation() == TopAbs_REVERSED else ix])
            faces.Next()
        obj = from_faces(np.vstack(blocks))
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(body, props)
        if not math.isclose(abs(props.Mass()), obj.volume(), rel_tol=.003):
            raise ValueError('STEP to mesh volume drift above 0.3%')
        yield obj
        bodies.Next()


def read_3mf(path):
    """Read build instances, including Bambu component references, without extracting ZIP files."""
    with zipfile.ZipFile(path) as z:
        if sum(f.file_size for f in z.infolist()) > 512 * 1024**2:
            raise ValueError('3MF too large for this reader')
        cache = {}
        def model(fn):
            if fn not in cache:
                root = ET.fromstring(z.read(fn))
                if root.get('unit', 'millimeter') != 'millimeter':
                    raise ValueError('Convert non-mm 3MF to STEP or mm first')
                cache[fn] = (root, {o.get('id'): o for o in root.findall('./{*}resources/{*}object')})
            return cache[fn]

        def visit(fn, node, parent, depth):
            if depth > 24:
                raise ValueError('Cyclic or deeply nested components')
            pathref = next((v for k, v in node.attrib.items() if k.endswith('}path')), '')
            if pathref:
                fn = posixpath.normpath(posixpath.join(posixpath.dirname(fn), pathref)).lstrip('/')
            obj = model(fn)[1][node.get('objectid')]
            mat = np.eye(4)
            if node.get('transform'):
                mat[:, :3] = np.array(node.get('transform').split(), float).reshape(4, 3)
            mat = mat @ parent
            mesh = obj.find('{*}mesh')
            if mesh is not None:
                pts = np.array([[float(v.get(a)) for a in 'xyz'] for v in mesh.find('{*}vertices')])
                ix = np.array([[int(t.get(a)) for a in ('v1','v2','v3')] for t in mesh.find('{*}triangles')])
                yield from from_faces((pts @ mat[:3, :3] + mat[3, :3])[ix]).decompose()
            for child in obj.findall('./{*}components/{*}component'):
                yield from visit(fn, child, mat, depth+1)

        entry = '3D/3dmodel.model'
        for item in model(entry)[0].findall('./{*}build/{*}item'):
            if item.get('printable', '1') != '0':
                yield from visit(entry, item, np.eye(4), 0)


def load(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext in ('.step', '.stp'):
        yield from step(path)
    elif ext == '.3mf':
        yield from read_3mf(path)
    elif ext == '.stl':
        data = path.read_bytes()
        if len(data) >= 84 and len(data) == 84 + 50 * struct.unpack_from('<I', data, 80)[0]:
            q = np.frombuffer(data, dtype=DT, offset=84)['xyz']
        else:
            q = np.array([line.split()[1:4] for line in data.splitlines()
                          if line.lstrip().lower().startswith(b'vertex ')], float)
        yield from from_faces(q).decompose()
    else:
        raise ValueError(f'Unsupported model: {path.name}')


def shape(cs):
    geom = Polygon()
    for contour in sorted(cs.to_polygons(), key=lambda p: -Polygon(p).area):
        geom = geom.symmetric_difference(Polygon(contour).buffer(0))
    return geom.buffer(0)


class Part:
    def __init__(self, obj, name, orient=None):
        if orient is not None:
            obj = obj.rotate(tuple(orient))
        else:
            # Move the shortest axis up. Prefer a broad base and keep engravings on top.
            size = np.diff(np.array(obj.bounding_box()).reshape(2,3),axis=0)[0]
            obj = obj.rotate([(0,90,0),(-90,0,0),(0,0,0)][int(size.argmin())])
            z0,z1 = obj.bounding_box()[2::3]
            if obj.slice(z0+.005).area() < .9999*obj.slice(z1-.005).area():
                obj = obj.rotate((180,0,0))
        a,b,c,d,e,f = obj.bounding_box()
        self.obj = obj.translate((-(a+d)/2, -(b+e)/2, -c))
        self.name = name
        self.h = f-c
        self.foot = shape(self.obj.project())
        self.top = shape(self.obj.slice(self.h-.005))
        self.base = shape(self.obj.slice(.005))
        if self.foot.is_empty or self.base.is_empty or self.h < .05:
            raise ValueError(f'No printable base for {name}')

    def stacked_on(self, lower, mode):
        if self.top.is_empty or lower.top.is_empty:
            return False
        if abs(lower.h - self.h) > .001:
            return False
        common = self.base.intersection(lower.top)
        if common.area < self.base.area * (.96 if mode=='tabs' else .88):
            return False
        if self.base.area < .88*self.foot.area or lower.top.area < .85*lower.foot.area:
            return False
        if mode == 'tabs' and not lower.top.buffer(1.5).covers(self.base):
            return False
        return True


def join_tabs(lower, upper, z, gap, width, length, count):
    """Breakaway contact patches on the outside rim. Reject unsupported locations."""
    common = lower.top.intersection(upper.base)
    rim = max(getattr(common, 'geoms', [common]), key=lambda g: g.area).exterior
    rect = Polygon([(-length/2,-width/2),(length/2,-width/2),
                    (length/2,width/2),(-length/2,width/2)])
    for shift in range(32):
        loc = []
        for k in range(count):
            s = (k + (shift+.5)/32) * rim.length/count
            x,y = rim.interpolate(s).coords[0]
            vec = np.subtract(rim.interpolate((s+.5)%rim.length).coords[0],
                              rim.interpolate((s-.5)%rim.length).coords[0])
            angle = math.degrees(math.atan2(vec[1],vec[0]))
            for sign in (1,-1):
                off = (width/2 + .30)*sign
                cx = x - math.sin(math.radians(angle))*off
                cy = y + math.cos(math.radians(angle))*off
                pad = translate(rotate(rect,angle),cx,cy)
                if common.contains(pad.buffer(.12)):
                    loc.append((cx,cy,angle))
                    break
        if len(loc) == count:
            boxes = [md.Manifold.cube((length,width,gap+.04),True).rotate((0,0,a))
                     .translate((x,y,z+gap/2)) for x,y,a in loc]
            return boxes,loc
    raise ValueError('No reliable outer rim for tabs. Review orientation or change layout.')
