"""Conservative nesting and stack planner. Coordinates are in the bed frame."""
import math
import numpy as np
import manifold3d as md
from shapely import Polygon, box, union_all
from shapely.affinity import rotate, translate
from PIL import Image, ImageDraw, ImageFont
from geometry import join_tabs, save_stl


def polygon(values):
    return Polygon([tuple(map(float, s.lower().split('x'))) for s in values])


def bed_for(machine, heads):
    outline = polygon(machine['printable_area'])
    bed = outline
    areas = machine.get('extruder_printable_area', [])
    for head in heads:
        if areas:
            bed = bed.intersection(polygon(areas[head-1].split(',')))
    for k in ('bed_exclude_area', 'wrapping_exclude_area'):
        if machine.get(k):
            bed = bed.difference(polygon(machine[k]))
    heights = [float(machine['printable_height'])]
    heights.extend(float(machine['extruder_printable_height'][i-1]) for i in heads
                   if machine.get('extruder_printable_height'))
    return outline, bed, min(heights)


def plans(parts, level, mode, layer):
    pending = list(parts)
    groups = []
    while pending:
        g = [pending.pop(0)]
        while len(g) < level:
            if abs(g[-1].h/layer-round(g[-1].h/layer)) > .002:
                break
            for i,p in enumerate(pending):
                if p.stacked_on(g[-1], mode):
                    g.append(pending.pop(i))
                    break
            else:
                break
        groups.append(g)
    return groups


def site_list(bed, n, footprint, placed):
    x0,y0,x1,y1 = bed.bounds
    w,h = footprint.bounds[2:]
    # Corners, centres of existing cavities, aligned rows and clearance candidates.
    xs,ys = {x0+w,x1-w,(x0+x1)/2}, {y0+h,y1-h,(y0+y1)/2}
    for old in placed:
        a,b,c,d = old.bounds
        xs.update((a-w-4,c+w+4,(a+c)/2))
        ys.update((b-h-4,d+h+4,(b+d)/2))
        for geom in getattr(old, 'geoms', [old]):
            for ring in getattr(geom, 'interiors', []):
                centre = Polygon(ring).representative_point()
                yield centre.x,centre.y
    for y in sorted(ys):
        for x in sorted(xs):
            yield x,y
    if placed:
        for y in np.arange(y0+h, y1-h+.01, max(4,h/3)):
            for x in np.arange(x0+w, x1-w+.01, max(4,w/3)):
                yield float(x),float(y)


def pack(groups, bed, tower):
    outline = bed
    safe = bed.buffer(-3,join_style='mitre')
    if safe.is_empty:
        return
    groups = sorted(groups,key=lambda g:-g[0].foot.envelope.area)
    footprints = [union_all([p.foot for p in g]).simplify(.015) for g in groups]
    if sum(p.area for p in footprints) > safe.area:
        return
    # Prefer a spread grid, especially for 2x2 dual-head prints with a central tower.
    n = len(groups)
    def try_layout(sites):
        placed, poses = [], []
        for i,f in enumerate(footprints):
            options = [(a,rotate(f,a,origin=(0,0))) for a in (0,90)]
            for angle,q in options:
                found=False
                for cx,cy in ([sites[i]] if sites else site_list(safe,n,q,placed)):
                    moved = translate(q,cx,cy)
                    if safe.covers(moved) and all(moved.distance(s)>=3.9 for s in placed):
                        placed.append(moved)
                        poses.append((float(cx),float(cy),angle))
                        found=True
                        break
                if found:break
            else:return
        if not tower:
            return groups,poses,None
        x0,y0,x1,y1=outline.bounds
        cx,cy=(x0+x1)/2,(y0+y1)/2
        positions=[(cx,cy)]
        positions+=sorted(((x,y) for x in np.arange(x0+22,x1-21,4)
                           for y in np.arange(y0+22,y1-21,4)),key=lambda p:math.dist(p,(cx,cy)))
        for x,y in positions:
            # Reserve the brim and a margin outside the nominal 30 mm tower.
            pad=box(x-18,y-18,x+18,y+18)
            if safe.covers(pad) and all(pad.distance(s.convex_hull)>4 for s in placed):
                return groups,poses,(round(float(x)-15,2),round(float(y)-15,2))
    x0,y0,x1,y1=bed.bounds
    w=max(max(abs(p.bounds[0]),abs(p.bounds[2])) for p in footprints)
    h=max(max(abs(p.bounds[1]),abs(p.bounds[3])) for p in footprints)
    for cols in sorted(range(1,n+1),key=lambda c:abs(c-math.sqrt(n))):
        rows=math.ceil(n/cols)
        if cols*(2*w+4)+2>x1-x0+.01 or rows*(2*h+4)+2>y1-y0+.01:continue
        for margin in (5.9,3.35,3.05):
            xs=np.linspace(x0+w+margin,x1-w-margin,cols) if cols>1 else [(x0+x1)/2]
            ys=np.linspace(y0+h+margin,y1-h-margin,rows) if rows>1 else [(y0+y1)/2]
            r=try_layout([(x,y) for y in ys for x in xs])
            if r:return r
    return try_layout(None)


def arrange(parts, machine, cfg):
    mode,layer=cfg['mode'],cfg['layer']
    main,aux=cfg['heads']
    for depth in range(1,min(len(parts),cfg.get('max_depth',3))+1):
        dual = depth>1 and mode=='interface'
        outline,bed,limit=bed_for(machine,[main,aux] if dual else [main])
        groups=plans(parts,depth,mode,layer)
        gap=layer*(2 if dual else 1)
        if any(sum(p.h for p in g)+(len(g)-1)*gap > limit for g in groups):break
        fit=pack(groups,bed,dual)
        if fit:
            return fit,outline,bed,mode if depth>1 else 'flat',gap
    raise ValueError('No verified one-plate layout. Check orientation, exclusions and stack compatibility. Do not scale.')


def build(parts,machine,cfg,out):
    (groups,poses,tower),outline,bed,mode,gap=arrange(parts,machine,cfg)
    layer=cfg['layer']
    tab=cfg.get('tabs',[.82,1.74,4])
    if not (0 < tab[0] <= tab[1] and isinstance(tab[2],int) and 3<=tab[2]<=12):
        raise ValueError('tabs must be [width, length, count]')
    items,paths=[],[]
    for no,(group,(x,y,a)) in enumerate(zip(groups,poses),1):
        z=0
        stack=[]
        bodies=[]
        for i,p in enumerate(group):
            bodies.append(p.obj.translate((0,0,z)))
            row=dict(id=p.name,bottom=round(z,5),height=round(p.h,5))
            z+=p.h
            if i < len(group)-1:
                row['interface_layers']=[int(round(z/layer))+j+1 for j in range(round(gap/layer))]
                if mode=='tabs':
                    boxes,loc=join_tabs(p,group[i+1],z,gap,*tab)
                    bodies.extend(boxes)
                    row['tabs_local_mm']=loc
                z+=gap
            stack.append(row)
        obj=md.Manifold.batch_boolean(bodies,md.OpType.Add)
        if obj.status()!=md.Error.NoError or len(obj.decompose())!=(len(group) if mode=='interface' else 1):
            raise ValueError('Bad stack connectivity or tab union')
        obj=obj.rotate((0,0,a)).translate((x,y,0))
        path=out/f'group_{no:02d}.stl'
        save_stl(path,obj)
        paths.append(path)
        items.append(dict(file=path.name,xy=[x,y],angle=a,parts=stack))
    pic=Image.new('RGB',(1100,1170),'#f2f6f7')
    pen=ImageDraw.Draw(pic)
    font=ImageFont.load_default(size=26)
    a,b,c,d=outline.bounds
    scale=1000/max(c-a,d-b)
    def px(x,y):return 50+(x-a)*scale,70+(d-y)*scale
    def draw(geom,color,hole):
        for g in getattr(geom,'geoms',[geom]):
            if not hasattr(g,'exterior'):continue
            pen.polygon([px(*q) for q in g.exterior.coords],fill=color)
            for ring in g.interiors:pen.polygon([px(*q) for q in ring.coords],fill=hole)
    draw(outline,'#e7c0b8','white')
    draw(bed,'#e4e9ed','#e7c0b8')
    for g,(x,y,r) in zip(groups,poses):
        draw(translate(rotate(g[0].foot,r,origin=(0,0)),x,y),'#155d70','#e4e9ed')
    for g,(x,y,r) in zip(groups,poses):
        u,v=px(x,y)
        pen.text((u,v),' / '.join(p.name for p in g),font=font,fill='white',stroke_width=3,stroke_fill='#102936',anchor='mm')
    if tower:
        x,y=tower
        draw(box(x,y,x+30,y+30),'#df8d3a','white')
    pen.text((50,20),'BOTTOM  /  TOP     +     '+mode.upper(),font=font,fill='#102936')
    pen.text((50,1100),'FRONT    |    Orange = prime tower    |    Red = excluded',font=font,fill='#102936')
    pic.save(out/'layout.png')
    return paths,dict(mode=mode,tower=tower,groups=items,bed_bounds=bed.bounds,
                      expected_layers=math.ceil(max(r['bottom']+r['height'] for i in items for r in i['parts'])/layer-.0001))
