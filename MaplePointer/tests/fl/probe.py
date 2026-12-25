"""Disposable Windows runner only. Open a fresh trial. Never load a user file."""
import ctypes as c
import os
import sys
import time
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from win32 import U, H, I, L, P, R, ENUM, api, title, identity, choices, Windows, Target, w
from engine import Pointer

U.SetProcessDpiAwarenessContext(-4)
api(U, "EnumChildWindows", I, H, ENUM, L)
api(U, "GetWindowRect", I, H, c.POINTER(R))
api(U, "GetCursorPos", I, c.POINTER(P))
out = Path("evidence")
out.mkdir(exist_ok=True)


def children(hwnd):
    result = []

    @ENUM
    def add(h, _):
        if U.IsWindowVisible(h):
            result.append(h)
        return 1
    U.EnumChildWindows(hwnd, add, 0)
    return result


def rect(h):
    r = R()
    U.GetWindowRect(h, c.byref(r))
    return (r.left, r.top, r.right-r.left, r.bottom-r.top)


def describe(t, prefix):
    r = R()
    U.GetClientRect(t.hwnd, c.byref(r))
    print(prefix, t.kind, ascii(title(t.hwnd)[:85]), rect(t.hwnd),
          "enabled", bool(U.IsWindowEnabled(t.hwnd)), "active", U.GetForegroundWindow() == t.hwnd)
    info = [(identity(h)[2], rect(h), title(h)[:52]) for h in children(t.hwnd)]
    print("children", len(info), ascii(info[:14]))
    (out / (prefix+".txt")).write_text("\n".join(str(x) for x in info), encoding="utf-8")
    if 0 < r.right*r.bottom < 12000000:
        for flag in (3,1):
            image = Windows()._capture_once(t, (r.right,r.bottom), flag)
            if image:
                (out / (prefix+".png")).write_bytes(image)
                break


import threading
import json

def cursor():
    pt = P()
    if not U.GetCursorPos(c.byref(pt)):
        raise RuntimeError("GetCursorPos failed")
    return pt.x, pt.y


def measure(t, xy, end=None, name='measurement'):
    """Exercise the unmodified public pointer API. Sample focus and cursor independently."""
    io = Windows()
    ptr = Pointer(io,t)
    fg, mouse = io.foreground(), cursor()
    print("start", name, "target", t.kind, "foreground", identity(fg)[2], "cursor", mouse)
    if not fg or identity(fg)[0] == t.pid:
        print("blocked: target must be in the background")
        return False
    done = threading.Event()
    stats = {'samples':0, 'max_cursor_displacement_px':0, 'changed_foreground':False}
    def sample():
        while True:
            a,b=cursor()
            stats['samples']+=1
            stats['max_cursor_displacement_px']=max(stats['max_cursor_displacement_px'],abs(a-mouse[0]),abs(b-mouse[1]))
            stats['changed_foreground'] |= io.foreground()!=fg
            if done.wait(.004):
                break
    worker=threading.Thread(target=sample,daemon=True)
    worker.start()
    try:
        token, size, image = ptr.capture()
        (out/(name+'-before.png')).write_bytes(image)
        print("hit", io.hit(t, xy).kind, xy, end, size)
        if end is None:
            ptr.act(token,"click",*xy)
        else:
            ptr.act(token,"drag",*xy,*end,duration_ms=930)
        stats["sent"]=True
    except Exception as exc:
        stats["error"]=str(exc)
    finally:
        time.sleep(.55)
        done.set()
        worker.join()
    stats['start_cursor']=mouse
    stats['end_cursor']=cursor()
    stats['requested']=[xy,end]
    if stats['samples']<3:
        raise RuntimeError('Incomplete observation')
    (out/(name+'.json')).write_text(json.dumps(stats,indent=2))
    print("result",name,ascii(stats))
    describe(t,name+"-after")
    return not stats["changed_foreground"] and not stats["max_cursor_displacement_px"] and stats.get("sent", False)


api(U, "WindowFromPoint", H, P)
api(U, "SetCursorPos", I, I, I)
api(U, "mouse_event", None, w.DWORD, w.DWORD, w.DWORD, w.DWORD, c.c_size_t)
api(U, "SetForegroundWindow", I, H)


def guest_mouse(t, xy, end=None):
    """Real input for setup and the separate control experiment ONLY on this disposable desktop."""
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("No local desktop input")
    p = P(*xy)
    if not U.ClientToScreen(t.hwnd,c.byref(p)):
        return False
    def on_target():
        return (U.GetAncestor(U.WindowFromPoint(p),2)==t.hwnd and identity(t.hwnd)[0]==t.pid)
    if not on_target() or not U.SetCursorPos(p.x,p.y):
        return False
    time.sleep(.18)
    if not on_target() or cursor()!=(p.x,p.y):
        return False
    U.mouse_event(2,0,0,0,0)
    try:
        time.sleep(.1)
        if end:
            for i in range(1,41):
                if U.GetForegroundWindow()!=t.hwnd:
                    return False
                U.SetCursorPos(p.x+round((end[0]-xy[0])*i/40),p.y+round((end[1]-xy[1])*i/40))
                time.sleep(.02)
    finally:
        U.mouse_event(4,0,0,0,0)
    time.sleep(.6)
    return True


def prepare(proc):
    def windows():
        return [t for t in choices() if t.pid==proc.pid and t.kind!="THintWindow"]
    for _ in range(8):
        time.sleep(.7)
        for t in windows():
            if t.kind=="#32770" and t.title=="FL Studio ASIO Error":
                U.PostMessageW(t.hwnd,0x10,0,0)
            if t.kind=="TWelcomeWizard" and t.title.startswith("Welcome to FL Studio"):
                U.SetForegroundWindow(t.hwnd)
                time.sleep(.25)
                module=next((h for h in children(t.hwnd) if identity(h)[2]=="TGDPRModule"),None)
                if module:
                    x,y,width,height=rect(module)
                    a,b,*_=rect(t.hwnd)
                    if (width,height)==(740,188):
                        print("Decline usage data:",guest_mouse(t,(x-a+446,y-b+116)))
                elif rect(t.hwnd)[2:]==(874,573):
                    print("Dismiss welcome:",guest_mouse(t,(860,15)))
                    if U.IsWindowVisible(t.hwnd):
                        U.PostMessageW(t.hwnd,0x10,0,0)
        main=next((t for t in windows() if t.kind=='TFruityLoopsMainForm'),None)
        if main and U.IsWindowEnabled(main.hwnd) and len(windows())==1:
            break
    time.sleep(1.5)
    return windows()


def owned(pid):
    windows=[]
    @ENUM
    def add(h,_):
        if U.IsWindowVisible(h) and identity(h)[0]==pid and identity(h)[2]!='THintWindow':
            windows.append(Target(h,*identity(h),title(h)))
        return 1
    U.EnumWindows(add,0)
    return windows

def select_touch(t):
    U.SetForegroundWindow(t.hwnd)
    time.sleep(.4)
    if U.GetForegroundWindow()!=t.hwnd:
        raise RuntimeError("FL not active")
    U.PostMessageW(t.hwnd,0x100,0x79,0x440001)
    U.PostMessageW(t.hwnd,0x101,0x79,0xc0440001)
    time.sleep(1.2)
    settings=next(w for w in owned(t.pid) if w.kind=='TMIDIForm')
    if rect(settings.hwnd)[2]!=668:
        raise RuntimeError("Unexpected scaling")
    guest_mouse(settings,(145,47))
    describe(settings,'general')
    def panel(label):
        return next((h for h in children(settings.hwnd) if identity(h)[2]=='TVectorPanel' and label==title(h)),None)
    x,y,w,h=rect(settings.hwnd)
    target=panel('Input') or panel('GUI input') or panel('GUI Input')
    if not target or rect(target)[1]+80>y+h:
        display=panel('Display')
        if display:
            a,b,width,height=rect(display)
            guest_mouse(settings,(a-x+width-10,b-y+10))
        else:
            guest_mouse(settings,(627,90))
        describe(settings,'compact')
        target=panel('Input') or panel('GUI input') or panel('GUI Input')
    if not target:
        raise RuntimeError('Cannot locate general input panel')
    a,b,width,height=rect(target)
    if not (y+60 < b < y+h-55):
        raise RuntimeError('Control outside settings')
    before={v.hwnd for v in owned(t.pid)}
    print('input panel',rect(target))
    guest_mouse(settings,(a-x+118,b-y+39))
    menu=[v for v in owned(t.pid) if v.hwnd not in before]
    for i,item in enumerate(menu[:4]):
        describe(item,'menu'+str(i))
    if not menu:
        describe(settings,'menu-inline')
    popup=next((m for m in menu if 38<rect(m.hwnd)[3]<135 and 80<=rect(m.hwnd)[2]<400),None)
    if popup:
        left,top,width,height=rect(popup.hwnd)
        print('choose touch',popup.kind,guest_mouse(popup,(width//2,height-11)))
    else:
        # Only in the trial settings: navigate the three-option list.
        api(U,'keybd_event',None,c.c_ubyte,c.c_ubyte,w.DWORD,c.c_size_t)
        for key in (0x24,0x28,0x28,0x0d):
            if identity(U.GetForegroundWindow())[0]!=t.pid:
                break
            U.keybd_event(key,0,0,0)
            U.keybd_event(key,0,2,0)
            time.sleep(.14)
    time.sleep(.45)
    if U.IsWindowVisible(settings.hwnd):
        describe(settings,'selected')
        U.PostMessageW(settings.hwnd,0x10,0,0)
    time.sleep(1.0)
    if not U.IsWindowEnabled(t.hwnd):
        raise RuntimeError('Still in preferences')


def concurrent(t, root, editor, top, xy, end, name):
    """Drive the disposable foreground editor while the background fader is moving."""
    if os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':
        raise RuntimeError('Guest test only')
    events=[]
    for evt,what in [('<ButtonPress-1>','down'),('<B1-Motion>','move'),('<ButtonRelease-1>','up')]:
        editor.bind(evt,lambda e,key=what:events.append((key,e.x_root,e.y_root,time.monotonic())))
    root.update()
    y=260
    xs=range(310,703,4)
    for x in xs:
        if U.GetAncestor(U.WindowFromPoint(P(x,y)),2)!=top:
            raise RuntimeError("Editor missing")
    U.SetCursorPos(xs[0],y)
    time.sleep(.1)
    root.update()
    if cursor()!=(xs[0],y) or U.GetForegroundWindow()!=top:
        raise RuntimeError('Editor not active')
    io=Windows()
    p=Pointer(io,t)
    frame,_,png=p.capture()
    (out/(name+'-before.png')).write_bytes(png)
    report={'samples':0, 'changed_foreground':False, 'off_path':0}
    done=threading.Event()
    def watch():
        while not done.is_set():
            a,b=cursor()
            report['samples']+=1
            report['changed_foreground'] |= io.foreground()!=top
            report['off_path']+=int(b!=y or not xs[0]<=a<=xs[-1])
            done.wait(.003)
    def act():
        try:
            p.act(frame,'drag',*xy,*end,duration_ms=920)
            report['sent']=True
        except Exception as e:
            report['error']=str(e)
    monitor=threading.Thread(target=watch,daemon=True)
    worker=threading.Thread(target=act,daemon=True)
    monitor.start()
    U.mouse_event(2,0,0,0,0)
    try:
        for i,x in enumerate(xs):
            root.update()
            if io.foreground()!=top:
                p.stop()
                break
            if i==7:
                worker.start()
            U.SetCursorPos(x,y)
            time.sleep(.015)
    finally:
        U.mouse_event(4,0,0,0,0)
    if worker.ident:
        worker.join(3)
    for _ in range(20):
        root.update()
        time.sleep(.02)
    done.set()
    monitor.join()
    report['down'] = sum(1 for a,*_ in events if a=='down')
    report['up'] = sum(1 for a,*_ in events if a=='up')
    report['moves'] = sum(1 for a,*_ in events if a=='move')
    report['full_path'] = (bool(events) and events[0][:3]==('down',xs[0],y)
                           and events[-1][:3]==('up',xs[-1],y)
                           and all(ev[2]==y for ev in events))
    print('result',name,ascii(report))
    (out/(name+'.json')).write_text(json.dumps(report,indent=2))
    describe(t,name+'-after')
    return report


def test_mixer(t):
    # Verify the known mixer layout from the stock trial's empty project.
    handles=[h for h in children(t.hwnd) if identity(h)[2]=='TFXForm' and title(h).startswith('Mixer')]
    if len(handles)!=1:
        print('No visible mixer')
        return
    mixer=handles[0]
    x,y,width,height=rect(mixer)
    pt=P(x,y)
    U.ScreenToClient(t.hwnd,c.byref(pt))
    xy=(pt.x+83,pt.y+259)
    panel=Windows().hit(t,xy)
    print("mixer",rect(mixer),"panel",panel.kind,rect(panel.hwnd))
    if height!=500 or panel.kind!='TVectorPanel' or rect(panel.hwnd)!=(x+7,y+28,88,465):
        print('Unrecognized layout')
        return
    # Create an independent foreground window that actually covers the fader.
    import tkinter as tk
    root=tk.Tk()
    root.title("Foreground editor")
    root.geometry('680x455+210+155')
    editor=tk.Text(root)
    editor.pack(fill='both',expand=True)
    root.attributes('-topmost',True)
    root.update()
    editor.focus_force()
    root.update()
    top=U.GetAncestor(root.winfo_id(),2)
    U.SetForegroundWindow(top)
    root.update()
    time.sleep(.35)
    print("editor in foreground",U.GetForegroundWindow()==top,"covering mixer",
          U.GetAncestor(U.WindowFromPoint(P(x+83,y+259)),2)==top)
    try:
        # Choose distinct untouched strips. Only the system pointer's initial Y differs
        # between otherwise identical drag requests on Inserts 1 and 2.
        trials = [
            ('fader', 137, 259, 54, 200),
            ('below', 181, 259, 54, 575),
            ('mute', 215, 163, 0, 200),
            ('master', 83, 259, 54, 575),
        ]
        for label,offset,level,dy,cy in trials:
            start=(pt.x+offset,pt.y+level)
            finish=(start[0],start[1]+dy) if dy else None
            editor.focus_force()
            U.SetForegroundWindow(top)
            root.update()
            if U.GetForegroundWindow()!=top:
                guest_mouse(Target(top,*identity(top),'editor'),(36,36))
                root.update()
            # Park the guest cursor over the foreground editor BEFORE sampling.
            if U.GetAncestor(U.WindowFromPoint(P(720,cy)),2)!=top:
                raise RuntimeError("Foreground control missing")
            U.SetCursorPos(720,cy)
            time.sleep(.35)
            root.update()
            if U.GetForegroundWindow()==top and cursor()==(720,cy):
                measure(t,start,finish,label)
            else:
                print('No focus on editor',label)
            root.update()
        if U.GetForegroundWindow()==top:
            concurrent(t, root, editor, top, (pt.x+225,pt.y+259), (pt.x+225,pt.y+313), 'simultaneous')
    finally:
        root.destroy()


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Only runs on GitHub-hosted Windows runners")
    app = Path(os.environ["FL_APP"])
    proc = subprocess.Popen([str(app)], cwd=app.parent)
    print("FL process", proc.pid)
    last = None
    for i in range(8):
        time.sleep(2)
        items = [t for t in choices() if t.pid == proc.pid]
        current = [(t.kind, t.title[:70]) for t in items]
        if current != last:
            print(i*2+2, "s", ascii(current))
            last = current
        if proc.poll() is not None:
            print("Exit", proc.returncode)
            break
    items=prepare(proc)
    for k,t in enumerate(items[:8]):
        describe(t, "fl-%02d" % k)

    for t in items:
        if t.kind=="TFruityLoopsMainForm" and U.IsWindowEnabled(t.hwnd) and len(items)==1:
            select_touch(t)
            test_mixer(t)
    if not (out/'fader.json').exists() or not (out/'simultaneous-after.png').exists():
        raise SystemExit("Incomplete GUI experiment. Inspect the captured FL windows.")


if __name__ == "__main__":
    main()
