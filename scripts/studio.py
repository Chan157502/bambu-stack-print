"""Generate an editable project from trusted, locally installed Bambu profiles."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json, os, re, subprocess
from xml.etree import ElementTree as ET
from geometry import read_3mf
import numpy as np


def locate(exe=None):
    candidates = [exe, os.getenv('BAMBU_STUDIO'), 'C:/Program Files/Bambu Studio/bambu-studio.exe',
                  'C:/Program Files (x86)/Bambu Studio/bambu-studio.exe']
    for name in candidates:
        if name and Path(name).is_file():
            return Path(name).resolve()
    raise FileNotFoundError('Supply --studio with the local Bambu Studio executable')


def preset(root, kind, name, depth=0):
    folder = root/kind
    path = (folder/(name+'.json')).resolve()
    if depth>16 or path.parent != folder.resolve():
        raise ValueError('Invalid profile path or cycle')
    d=json.loads(path.read_text(encoding='utf-8-sig'))
    base = preset(root,kind,d['inherits'],depth+1) if d.get('inherits') else {}
    for template in d.get('include',[]):
        base.update(preset(root,kind,template,depth+1))
    base.update(d)
    for k in ('inherits','include'):
        base.pop(k,None)
    return base


def profiles(exe,cfg):
    root=exe.parent/'resources/profiles/BBL'
    machine=preset(root,'machine',cfg['machine'])
    process=preset(root,'process',cfg.get('process') or machine['default_print_profile'])
    model=preset(root,'filament',cfg['material'])
    heads=len(machine['nozzle_diameter'])
    if cfg.get('mode','auto') not in ('auto','tabs','interface'):
        raise ValueError('Choose auto, tabs or interface')
    mode=cfg.get('mode','auto')
    if mode=='auto':
        mode='interface' if heads>1 else 'tabs'
    if mode=='interface' and (heads<2 or not cfg.get('support')):
        raise ValueError('Confirm both nozzle assignments and the dedicated support preset')
    if cfg['plate'] not in ['Supertack Plate','Textured PEI Plate','Hot Plate','Cool Plate','Engineering Plate']:
        raise ValueError('Check the exact plate name in Bambu Studio')
    if heads>1 and 'heads' not in cfg:
        raise ValueError('Confirm the model and interface head numbers')
    main,aux=cfg.get('heads',[1,2])
    if not 1<=main<=heads or (mode=='interface' and (main==aux or not 1<=aux<=heads)):
        raise ValueError('Invalid head map')
    materials=[model]
    if mode=='interface':
        materials.append(preset(root,'filament',cfg['support']))
        if materials[1].get('filament_is_support')!=['1']:
            raise ValueError('Choose a dedicated compatible support material')
    if model.get('filament_is_support')==['1']:
        raise ValueError('Support cannot be assigned to the model')
    for d in [process,*materials]:
        if d.get('compatible_printers') and machine['name'] not in d['compatible_printers']:
            raise ValueError(f"Incompatible preset {d['name']}")
    cfg.update(mode=mode,layer=float(process['layer_height']),heads=[main,aux])
    return machine,process,materials


def run(exe,folder,args):
    folder.mkdir(exist_ok=False)
    r=subprocess.run([str(exe),*map(str,args)],cwd=folder,timeout=420,
                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),capture_output=True)
    report=folder/'result.json'
    data=json.loads(report.read_text(encoding='utf8')) if report.exists() else {}
    if r.returncode or data.get('return_code')!=0:
        raise RuntimeError(f"Studio failed ({r.returncode}): {data.get('error_string','no result.json')}")
    return data


def project(exe,presets,cfg,plan,files,out):
    m,p,filaments=presets
    dual=plan['mode']=='interface'
    if not dual:
        filaments=filaments[:1]
    layer=str(cfg['layer'])
    opts=dict(brim_type='no_brim',wall_loops='3',print_sequence='by layer',
              enable_support='0',enable_prime_tower='0',thick_bridges='0',layer_height=layer,
              initial_layer_print_height=layer,adaptive_layer_height='0')
    if dual:
        opts.update(enable_support='1',support_type='normal(auto)',support_style='snug',
                    support_filament='1',support_interface_filament='2',support_top_z_distance='0',
                    support_bottom_z_distance='0',support_interface_pattern='rectilinear',
                    support_interface_spacing='0',support_bottom_interface_spacing='0',
                    support_interface_top_layers='2',support_interface_bottom_layers='2',
                    support_object_xy_distance='0.65',support_object_first_layer_gap='0.6',
                    independent_support_layer_height='0',support_on_build_plate_only='0',
                    flush_into_support='0',enable_prime_tower='1',prime_tower_width='30',prime_tower_brim_width='2')
        p.update(wipe_tower_x=[str(plan['tower'][0])],wipe_tower_y=[str(plan['tower'][1])])
    p.update(opts,curr_bed_type=cfg['plate'])
    ids=[str(h) for h in cfg['heads'][:len(filaments)]]
    n=len(m['nozzle_diameter'])
    nozzles=dict(extruder_nozzle_count=['1']*n,extruder_nozzle_slot=list(map(str,range(n))),
      extruder_nozzle_diameter=m['nozzle_diameter'],extruder_nozzle_volume_type=['Standard']*n,
      extruder_nozzle_stats=['Standard#1']*n,extruder_nozzle_stats_new=['Standard#1']*n)
    if n>1:
        p.update(nozzles,filament_map_mode='Manual',filament_map=ids,filament_map_2=ids,
                 filament_nozzle_map=ids,filament_volume_map=['0']*len(ids))
    for f,color in zip(filaments,['#245982','#E9E4CC']):
        f['filament_colour']=[color]
    configs=[]
    for i,d in enumerate([m,p,*filaments]):
        path=out/f'preset_{i}.json'
        path.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
        configs.append(str(path))
    tmp=out/'export'
    run(exe,tmp,['--load-settings',';'.join(configs[:2]),'--load-filaments',';'.join(configs[2:]),
                 '--orient','0','--arrange','0','--export-3mf','raw.3mf',*files])
    target=out/'plate.3mf'
    with ZipFile(tmp/'raw.3mf') as src,ZipFile(target,'x',ZIP_DEFLATED) as dst:
        for key in src.namelist():
            raw=src.read(key)
            if key=='Metadata/project_settings.config':
                d=json.loads(raw)
                # Without this delta list the desktop app may silently reset support to off.
                d.update(opts)
                d['different_settings_to_system']=[';'.join(sorted(opts))]+['']*(len(ids)+1)
                if n>1:
                    d.update(nozzles,filament_map_mode='Manual',filament_map=ids,filament_map_2=ids,
                             filament_nozzle_map=ids,filament_volume_map=['0']*len(ids))
                raw=json.dumps(d,ensure_ascii=False,indent=2).encode()
            if key=='Metadata/model_settings.config' and n>1:
                node=ET.fromstring(raw)
                for plate in node.findall('plate'):
                    for attr,value in [('filament_map_mode','Manual'),('filament_maps',' '.join(ids)),
                                       ('filament_volume_maps',' '.join(['0']*len(ids)))]:
                        entry=plate.find(f"metadata[@key='{attr}']")
                        if entry is None:
                            entry=ET.SubElement(plate,'metadata',key=attr)
                        entry.set('value',value)
                raw=ET.tostring(node,encoding='utf-8',xml_declaration=True)
            dst.writestr(key,raw)
    return target


def verify(exe,target,plan,cfg,out):
    expected_count=sum(len(group['parts']) for group in plan['groups']) if plan['mode']=='interface' else len(plan['groups'])
    if len(list(read_3mf(target))) != expected_count:
        raise ValueError('Body count changed at project export')
    results=run(exe,out/'verify',['--slice','0','--export-3mf','audit.3mf',target])
    if len(results.get('sliced_plates',[]))!=1:
        raise ValueError('Expected one sliced plate')
    summary=results['sliced_plates'][0]
    with ZipFile(out/'verify/audit.3mf') as z:
        d=json.loads(z.read('Metadata/project_settings.config'))
        meta=ET.fromstring(z.read('Metadata/slice_info.config'))
        gc=z.read('Metadata/plate_1.gcode').decode()
        boxes=json.loads(z.read('Metadata/plate_1.json'))
    def require(condition,msg):
        if not condition:raise ValueError(msg)
    require(d['printer_settings_id']==cfg['machine'] and d['curr_bed_type']==cfg['plate'],'Wrong machine or plate')
    require(d['print_sequence']=='by layer' and float(d['layer_height'])==cfg['layer'],'Wrong process')
    require(not meta.findall(".//metadata[@key='outside'][@value='true']"),'Outside bed')
    zs=[float(v) for v in re.findall(r'^; Z_HEIGHT: ([0-9.]+)',gc,re.M)]
    require(len(zs)==plan['expected_layers'] and np.allclose(zs,np.arange(1,len(zs)+1)*cfg['layer'],atol=.001),
            'Missing or non-uniform layers')
    splits=gc.split('; Z_HEIGHT: ')[1:]
    actual=[o for o in boxes['bbox_objects'] if o['name']!='wipe_tower']
    require(len(actual)==len(plan['groups']), 'First-layer placement count changed')
    for group in plan['groups']:
        obj=next((o for o in actual if o['name']==group['file']),None)
        require(obj is not None,'Stack missing from first layer')
        x,y=group['xy']
        a,b,c,e=obj['bbox']
        require(a<=x<=c and b<=y<=e,'Object displaced on import')
    expected={i for group in plan['groups'] for r in group['parts'] for i in r.get('interface_layers',[])}
    if plan['mode']=='interface':
        require(d['enable_support']=='1' and d['support_interface_filament']=='2','Interface disabled')
        require(all(float(d[k])==0 for k in ('support_top_z_distance','support_bottom_z_distance','support_interface_spacing')), 'Interface clearance changed')
        require(d['filament_map']==list(map(str,cfg['heads'])) and d['filament_settings_id']==[cfg['material'],cfg['support']],
                'Filament mapping changed')
        aux=meta.find(".//filament[@id='2']")
        require(aux is not None and aux.get('used_for_object')=='false' and aux.get('used_for_support')=='true',
                'Interface filament missing or used on part')
        for i in expected:
            require('; FEATURE: Support interface' in splits[i-1],'Missing interface extrusion')
        require(any(b['name']=='wipe_tower' for b in boxes['bbox_objects']),'Missing tower')
        slots=set()
        for m in meta.findall('.//layer_filament_list'):
            if '1' in m.get('filament_list','').split():
                for interval in m.get('layer_ranges','').split(','):
                    a,b=map(int,interval.split())
                    slots.update(range(a+1,b+2))
        require(expected.issubset(slots),'Support material missing from separator')
        extra=sorted(slots-expected)
    else:
        extra=[]
        require(d['enable_support']=='0','Support unexpectedly on')
        for i in expected:
            lines=splits[i-1].splitlines()
            points=[]
            for line in lines:
                if not line.startswith(('G1 ','G2 ','G3 ')):continue
                axes={k:float(v) for k,v in re.findall(r'([XYE])(-?[.\d]+)',line)}
                if 'X' in axes and 'Y' in axes and axes.get('E',0)>0:
                    points.append([axes['X'],axes['Y']])
            for g in plan['groups']:
                for row in g['parts']:
                    if i not in row.get('interface_layers',[]):continue
                    for x,y,_ in row['tabs_local_mm']:
                        offset=np.array([-y,x] if g['angle']==90 else [x,y])
                        require(points and np.linalg.norm(np.array(points)-offset-g['xy'],axis=1).min()<2.2,
                                'Tab did not survive slicing')
    report=dict(seconds=summary['total_predication'],grams=[f['total_used_g'] for f in summary['filaments']],
                layers=len(zs),separator_layers=sorted(expected),other_aux_layers=extra,
                studio_warning=summary.get('warning_message',''),tool_changes=re.findall(r'^T([0-9]{1,2})(?: |$)',gc,re.M),
                desktop_check='pending',physical_print='untested')
    (out/'audit.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    return report

