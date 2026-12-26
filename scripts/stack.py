"""Local-only assistant for preparing one editable Bambu Studio plate."""
from pathlib import Path
import argparse
import json
import os
import sys
import subprocess
from geometry import Part, load
from layout import build
from studio import locate, profiles, project, verify


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job',type=Path,help='UTF-8 JSON, input paths relative to job')
    parser.add_argument('--out',type=Path,required=True,help='New directory')
    parser.add_argument('--studio',help='Path of Bambu Studio executable')
    parser.add_argument('--plan',action='store_true',help='Geometry only, no Studio process')
    parser.add_argument('--open',action='store_true',help='Open verified project in the desktop app')
    args=parser.parse_args()
    cfg=json.loads(args.job.read_text(encoding='utf-8-sig'))
    if not cfg.get('machine') or not cfg.get('plate'):
        parser.error('Confirm printer and plate with the user first')
    exe=locate(args.studio)
    presets=profiles(exe,cfg)
    out=args.out.resolve()
    if ';' in str(out):parser.error('Choose an output path without semicolons')
    out.mkdir(exist_ok=False,parents=True)
    parts=[]
    inputs={}
    for spec in cfg['inputs']:
        path=(args.job.parent/spec['path']).resolve()
        copies=spec.get('copies',1)
        if type(copies) is not int or copies<1:parser.error('Expected positive copies')
        solids=list(load(path))
        if not solids:parser.error('Empty model')
        for body,solid in enumerate(solids,1):
            for _ in range(copies):
                name=f'{len(parts)+1:02d}'
                part=Part(solid,name,spec.get('rotate'))
                parts.append(part)
                inputs[name]=dict(source=path.name,body=body,mm=part.obj.bounding_box(),volume=part.obj.volume())
    if not parts:parser.error('Missing input parts')
    files,plan=build(parts,presets[0],cfg,out)
    plan['source_index']=inputs
    (out/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8')
    print('Parts',len(parts),'groups',len(files),'mode',plan['mode'],'layers',plan['expected_layers'])
    if args.plan:return
    target=project(exe,presets,cfg,plan,files,out)
    report=verify(exe,target,plan,cfg,out)
    print(target,report)
    if args.open:
        if report['other_aux_layers'] or report['studio_warning']:
            sys.exit('Review audit.json before opening the editable project')
        subprocess.Popen([str(exe),str(target)],cwd=exe.parent)


if __name__=='__main__':
    main()
