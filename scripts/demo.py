"""Generate an original three-hole benchmark. No external models or printer required."""
import json
import sys
from pathlib import Path
from geometry import md, save_stl, load
import math


def sample():
    ring=md.Manifold.cylinder(3,54,54,180)
    ring-=md.Manifold.cylinder(5,36,36,160).translate((0,0,-1))
    for i in range(3):
        a=math.radians(90+i*120)
        ring-=md.Manifold.cylinder(5,4,4,64).translate((45*math.cos(a),45*math.sin(a),-1))
    return ring


def main():
    out=Path(sys.argv[1])
    out.mkdir(parents=True,exist_ok=False)
    part=sample()
    save_stl(out/'sample.stl',part)
    recovered=next(load(out/'sample.stl'))
    if abs(recovered.volume()-part.volume())>.02:raise ValueError('Round-trip failed')
    for device in ['P2S','X2D']:
        d=dict(machine='Bambu Lab '+device+' 0.4 nozzle',material='Bambu PLA Basic @BBL '+device,
               plate='Textured PEI Plate',inputs=[dict(path='sample.stl',copies=7)])
        if device=='X2D':
            d.update(plate='Supertack Plate',heads=[1,2],support='Bambu Support For PLA @BBL X2D 0.4 nozzle')
            d['material']+=' 0.4 nozzle'
        (out/(device+'.json')).write_text(json.dumps(d,indent=2),encoding='utf8')

if __name__=='__main__':
    main()
