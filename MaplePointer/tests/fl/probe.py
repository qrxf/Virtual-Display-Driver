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
    ptr = Pointer(io, t, fl_enabled=True, visible_menu=name not in ("volume-default", "volume-desktop"))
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
        if name.startswith("view"):
            ptr.fl(token,'view',view=name[5:])
        elif name.startswith("volume"):
            ptr.fl(token,'volume',x=xy[0],y=xy[1],track='Insert 3' if name=='volume-desktop' else 'Insert 1',db=-6)
        elif end is None:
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
    p=Pointer(io,t,fl_enabled=True,visible_menu=True)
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
            p.fl(frame,'volume',x=xy[0],y=xy[1],track='Insert 2',db=-6)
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
        U.SetCursorPos(720,200)
        time.sleep(.25)
        root.update()
        for name,xy in [('step',(597,144)),('resetstep',(597,144)),
                        ('view-playlist',(320,60)),('view-piano_roll',(385,60)),
                        ('view-rack',(352,60)),('view-mixer',(450,60)),
                        ('volume-default',(pt.x+137,pt.y+259)),
                        ('volume',(pt.x+137,pt.y+259))]:
            if U.GetForegroundWindow()!=top:
                print('editor no longer active')
                break
            measure(t,xy,None,name)
            root.update()
        if U.GetForegroundWindow()==top:
            concurrent(t, root, editor, top, (pt.x+181,pt.y+259), None, 'simultaneous')
    finally:
        root.destroy()


def second_desktop(t):
    """Try Windows' normal new-desktop shortcut only on the disposable test VM."""
    if os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted" or not U.GetShellWindow():
        print("SKIP: no Windows Shell for virtual desktops")
        return
    from fl_ui import hidden_by_shell
    import tkinter as tk
    if hidden_by_shell(t):
        return
    U.SetForegroundWindow(t.hwnd)
    time.sleep(.4)
    if U.GetForegroundWindow()!=t.hwnd:
        print("SKIP: FL was not active at setup")
        return
    api(U,'keybd_event',None,c.c_ubyte,c.c_ubyte,w.DWORD,c.c_size_t)
    for vk in (0x5b,0x11,0x44):
        U.keybd_event(vk,0,0,0)
    for vk in (0x44,0x11,0x5b):
        U.keybd_event(vk,0,2,0)
    time.sleep(2)
    if not hidden_by_shell(t):
        print('SKIP: Windows shell did not cloak FL on a second desktop')
        return
    print('Confirmed shell cloak for FL')
    root=tk.Tk()
    editor=tk.Text(root)
    editor.pack()
    root.update()
    editor.focus_force()
    root.update()
    top=U.GetAncestor(root.winfo_id(),2)
    U.SetForegroundWindow(top)
    root.update()
    time.sleep(.35)
    try:
        if U.GetForegroundWindow()==top and hidden_by_shell(t):
            result=measure(t,(614,455),name="volume-desktop")
            from fl_controls import locate
            if result:
                png=(out/'volume-desktop-after.png').read_bytes()
                assert locate(png,(1024,728),(614,493),True)==(614,493)
                print('PASS: FL volume change on inactive virtual desktop')
            else:
                print('FAIL: hidden desktop value entry did not complete')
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
            test_mixer(t)
            second_desktop(t)
    if not (out/'volume.json').exists() or not (out/'simultaneous-after.png').exists():
        raise SystemExit("Incomplete GUI experiment. Inspect the captured FL windows.")


def verify():
    from fl_controls import locate
    blocked=json.loads((out/'volume-default.json').read_text())
    assert 'error' in blocked and not blocked['changed_foreground'] and blocked['max_cursor_displacement_px']==0, blocked
    print('PASS: default protection blocked the visible menu')
    for name in ('step','resetstep','view-mixer','view-rack','view-playlist','view-piano_roll','volume','simultaneous'):
        data=json.loads((out/(name+'.json')).read_text())
        assert data.get('sent') and not data['changed_foreground'], data
        assert not data.get('max_cursor_displacement_px',0), data
        if name=='simultaneous':
            assert not data['off_path'] and data['full_path'] and data['down']==data['up']==1 and data['moves']>40, data
    for name,x in [('volume',526),('simultaneous',570)]:
        for stage,y in [('before',455),('after',493)]:
            frame=(out/(name+'-'+stage+'.png')).read_bytes()
            assert locate(frame,(1024,728),(x,y),True)==(x,y)
    print('PASS: real FL mixer moved both faders to the expected -6 dB position with no observed pointer or focus interference')


if __name__ == "__main__":
    main()
    verify()
