"""Windows GUI helper. Limit actions to slice and the active filament grouping dialog."""
import argparse
import ctypes
import os
from pathlib import Path
import time

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('action',choices=['view','slice','confirm-group'])
    parser.add_argument('--capture',type=Path)
    args=parser.parse_args()
    if os.name!='nt':
        raise SystemExit('Use Bambu Studio desktop directly on this platform')
    import win32com.client
    import win32gui as w
    import win32process as process
    from PIL import ImageGrab
    ctypes.windll.user32.SetProcessDPIAware()
    if not args.project.is_file() or args.project.suffix.lower()!='.3mf':
        raise SystemExit('Expected a local 3MF')
    def windows(parent=None):
        found=[]
        def collect(h,_):
            if w.IsWindowVisible(h):
                found.append(h)
        if parent:w.EnumChildWindows(parent,collect,None)
        else:w.EnumWindows(collect,None)
        return found
    def pid(h):return process.GetWindowThreadProcessId(h)[1]
    roots=[h for h in windows() if w.GetWindowText(h).lstrip('* ').lower() in
           [args.project.stem.lower()+suffix for suffix in (' - bambustudio',' - bambu studio')]]
    if len(roots)!=1:
        raise SystemExit('Need exactly one matching project window. Inspect it manually.')
    root=roots[0]
    def active_window():
        dialogs=[h for h in windows() if pid(h)==pid(root) and w.GetClassName(h)=='#32770']
        if len(dialogs)>1:raise SystemExit('Multiple dialogs. Inspect manually.')
        return dialogs[0] if dialogs else root
    h=active_window()
    print('window',pid(root),w.GetWindowText(h))
    if h!=w.GetForegroundWindow():
        try:w.SetForegroundWindow(h)
        except Exception:pass
        time.sleep(.3)
    if args.action!='view':
        if args.action=='slice':
            if h!=root:raise SystemExit('Resolve the visible dialog first.')
            labels=['切片单盘','Slice plate','Slice Plate']
        else:
            if h==root or w.GetWindowText(h) not in ('耗材分组','Filament grouping','Filament Grouping'):
                raise SystemExit('No matching filament dialog')
            labels=['确认','Confirm','OK']
        targets=[a for a in windows(h) if w.GetWindowText(a) in labels and w.IsWindowEnabled(a)]
        if len(targets)!=1 or w.GetForegroundWindow()!=h:
            raise SystemExit('Focus the project or use the named slice control manually.')
        b=targets[0]
        l,t,r,d=w.GetWindowRect(b)
        pt=((l+r)//2,(t+d)//2)
        if w.WindowFromPoint(pt)!=b or pid(b)!=pid(root) or w.GetWindowText(b) not in labels:
            raise SystemExit('Control changed or obscured. No click sent.')
        x,y=w.ScreenToClient(b,pt)
        w.PostMessage(b,513,1,(y<<16)|x)
        w.PostMessage(b,514,0,(y<<16)|x)
        time.sleep(1)
    if args.capture:
        h=active_window()
        if w.GetForegroundWindow()!=h or args.capture.exists():
            raise SystemExit('Target is not foreground or capture exists.')
        ImageGrab.grab(bbox=w.GetWindowRect(h),all_screens=True).save(args.capture)

if __name__=='__main__':
    main()
