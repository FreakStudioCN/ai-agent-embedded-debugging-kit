"""T22 Z jog panel. The session runs in RAM only."""
import tkinter as tk
import ctypes
from pathlib import Path
from time import monotonic
from mpremote.transport_serial import SerialTransport
from serial.tools.list_ports import comports

source = Path(__file__).resolve().parents[2] / "firmware/observer_arm/arm.py"
session = """
import machine
if machine.unique_id().hex() != '3c0d0d6bf58c' or Pin(8)()!=1 or Pin(10)()!=0:
    raise OSError('check EN / relay')
CONFIRMED=True
POWER_DELAY_MS=500
AXES=(None,None,(1,-3200,3200,200))

def panel():
    poll=select.poll()
    poll.register(sys.stdin, select.POLLIN)
    a=Arm()
    beat=report=ticks_ms()
    n=total=seq=0
    frame=''
    hold=False
    renewed=beat
    try:
        while True:
            now=ticks_ms()
            if ticks_diff(now,beat)>550:
                break
            if poll.poll(0):
                c=sys.stdin.read(1)
                if not c or c=='q':
                    break
                if c in '0123456789,-' and len(frame)<13:
                    frame+=c
                    continue
                if c in '.+' and not frame:
                    beat=now
                    if c=='+' and hold:
                        renewed=now
                else:
                    seq+=1
                    if c in '!s':
                        if a.state!='fault':
                            total+=a.pos[2] or 0
                            a._off('stop' if c=='!' else '')
                        hold=False
                    elif c=='r' and a.state=='fault':
                        a.command('RESET')
                    elif c in 'mh' and a.state=='stopped' and ticks_diff(now,beat)<200:
                        n,hz=map(int,frame.split(','))
                        if not 1<=abs(n)<=3200 or not 20<=hz<=200:
                            raise ValueError('range')
                        hold=c=='h'
                        start=renewed=now
                        if a.command('M17')!='accepted':
                            a._off('start')
                    else:
                        a._off('command')
                    frame=''
            if hold and a.job is not None and ticks_diff(now,renewed)>180:
                a._off('hold_timeout')
            if a.job is not None and ticks_diff(now,start)>2500+abs(n)*65:
                a._off('timeout')
            reply=a.update()
            if a.enabled and a.job is None:
                if reply=='ok':
                    if a.command('REF Z 0')!='ok' or a.command('MOVE 0 0 %d %d'%(n,hz))!='accepted':
                        a._off('start')
                elif reply=='done' and a.pos[2]==n:
                    a._off()
                    total+=n
                    hold=False
                else:
                    a._off('motion')
            if ticks_diff(now,report)>=120:
                report=now
                print('@',a.state,a.live,total+(a.pos[2] or 0),seq,a.reason or '-')
            sleep_ms(1)
    finally:
        a._off()
        for p in a.inputs:
            p.irq(handler=None)
panel()
"""

root=tk.Tk()
root.title('T22  |  底座 Z 轴点动')
root.configure(bg='#f2f5fa')
root.resizable(False,False)
font='Microsoft YaHei UI'
def label(text,size=11,color='#243955'):
    w=tk.Label(root,text=text,font=(font,size),bg='#f2f5fa',fg=color)
    w.pack(pady=5)
    return w

label('底座 Z 轴    ·    手动点动',17)
label('COM63    /    X、Y 驱动关闭    /    无自动回零')
status=label('正在连接，请稍候',13)
limits=label('限位状态待读取')
steps=label('本次会话净指令步数   0')
size=tk.StringVar(value='64')
speed=tk.StringVar(value='20')
bar=tk.Frame(root,bg='#f2f5fa')
bar.pack(pady=7)
for i,(name,var) in enumerate((('定步微步数  1–3200',size),('目标速度  20–200 Hz',speed))):
    tk.Label(bar,text=name,font=(font,11),bg='#f2f5fa').grid(row=0,column=i,padx=18)
    tk.Entry(bar,textvariable=var,width=15,justify='center',font=(font,14)).grid(row=1,column=i)
hint=label('按住转动只使用速度，每次最多 3200 微步。',10)
armed=tk.BooleanVar()
check=tk.Checkbutton(root,text='已支撑双臂，底座周围无人，可随时切断 12V',variable=armed,
                     font=(font,11),bg='#f2f5fa')
check.pack(pady=8)
row=tk.Frame(root,bg='#f2f5fa')
row.pack(padx=22)
def button(parent,text,fn,color,width):
    return tk.Button(parent,text=text,command=fn,bg=color,fg='white',disabledforeground='#bfcbd9',
                     font=(font,13,'bold'),width=width,pady=9,relief='flat',takefocus=False)

port=None
last=beat=0
buf=b''
state='offline'
seq=0
pending=False
holding=False
mouse=ctypes.windll.user32.GetAsyncKeyState
left=2 if ctypes.windll.user32.GetSystemMetrics(23) else 1
def refresh():
    ready=state=='stopped' and armed.get() and not pending and not holding
    for b in (minus,plus,back,forward):
        b.config(state='normal' if ready or b is holding else 'disabled')
    reset.config(state='normal' if state=='fault' and not pending else 'disabled')

def fail(msg):
    global port,state
    if port:
        try:
            port.serial.write(b'q')
            port.close()
        except Exception:
            pass
    port=None
    state='offline'
    armed.set(False)
    refresh()
    status.config(text='连接已停止，请切断 12V',fg='#ad2339')
    limits.config(text=str(msg)[-95:],wraplength=470)
    root.title('T22 | 连接停止 '+str(msg)[-55:])

def send(key):
    global pending
    if port:
        try:
            port.serial.write(key)
            pending=max(pending,seq)+1
            refresh()
        except Exception as e:
            fail(e)

def jog(sign,button=None):
    global holding
    if state!='stopped' or not armed.get() or pending or holding:
        return
    try:
        n=3200 if button else int(size.get())
        hz=int(speed.get())
        if not 1<=n<=3200 or not 20<=hz<=200:
            raise ValueError
    except ValueError:
        hint.config(text='请输入整数，步数 1–3200，速度 20–200 Hz',fg='#ad2339')
        return
    if button:
        if not mouse(left)&0x8000:
            return
        holding=button
    hint.config(text='按住转动只使用速度，每次最多 3200 微步。',fg='#243955')
    send(f"{sign*n},{hz}{'h' if button else 'm'}".encode())

def release(event=None):
    global holding
    if holding:
        holding=False
        send(b's')

def stop(event=None):
    global holding
    holding=False
    armed.set(False)
    send(b'!')

minus=button(row,'定步反向   −',lambda:jog(-1),'#235b86',17)
plus=button(row,'定步原向   +',lambda:jog(1),'#176960',17)
minus.pack(side='left',padx=5)
plus.pack(side='left',padx=5)
row2=tk.Frame(root,bg='#f2f5fa')
row2.pack(pady=(10,0))
back=button(row2,'按住反转   −',None,'#235b86',17)
forward=button(row2,'按住原向转   +',None,'#176960',17)
for b,d in ((back,-1),(forward,1)):
    b.pack(side='left',padx=5)
    b.bind('<ButtonPress-1>',lambda e,d=d:jog(d,e.widget))
    b.bind('<Leave>',release)
root.bind_all('<ButtonRelease-1>',release)
def blur(event):
    if event.widget==root and (holding or state=='busy' or pending):
        stop()
root.bind('<FocusOut>',blur)
root.bind('<Unmap>',blur)
button(root,'停止并断开继电器    Esc',stop,'#b22b3a',36).pack(pady=11)
reset=button(root,'解除停止 / 清除故障',lambda:send(b'r'),'#475975',36)
reset.pack()
label('按住时松手或移出按钮即停。紧急时直接切断 12V。',10)
label('净步数为指令估计，非实测位置。关闭窗口释放串口。',10)
check.config(command=lambda:stop() if not armed.get() and (pending or state=='busy') else refresh())
root.bind('<Escape>',stop)
def close():
    if port:
        try:
            port.serial.write(b'q')
            port.close()
        except Exception:
            pass
    root.destroy()
root.protocol('WM_DELETE_WINDOW',close)
refresh()

def poll():
    global last,beat,state,pending,buf,seq,holding
    if not port:
        return
    try:
        now=monotonic()
        if now-last>0.75:
            raise OSError('未收到板端状态 '+repr(buf[-65:]))
        if holding and (not mouse(left)&0x8000 or root.focus_displayof() is None):
            release()
        if now-beat>0.045:
            port.serial.write(b'+' if holding else b'.')
            beat=now
        buf+=port.serial.read(port.serial.in_waiting)
        if b'\x04' in buf:
            raise OSError(buf.decode(errors='replace').replace('\x04',''))
        while b'\n' in buf:
            line,buf=buf.split(b'\n',1)
            if not line.startswith(b'@ '):
                continue
            _,state,mask,count,ack,reason=line.decode().split()
            seq=int(ack)
            last=now
            if state=='fault':
                armed.set(False)
                holding=False
            if seq>=pending:
                pending=False
                if state=='stopped':
                    holding=False
            title={'stopped':'就绪 · 继电器断开','busy':'按住转动中' if holding else '定步中','fault':'已停止 · '+reason}[state]
            root.title('T22 | 底座 Z 轴 · '+title)
            status.config(text=title,fg='#ad2339' if state=='fault' else '#176960')
            limits.config(text='     '.join(name+(' 触发/断线' if int(mask)&(1<<i) else ' 正常')
                                            for i,name in enumerate(('X 小臂','Y 大臂','Z 底座'))))
            steps.config(text='本次会话净指令步数   '+count)
            refresh()
        root.after(25,poll)
    except Exception as e:
        fail(e)

def connect():
    global port,last
    try:
        if not any(p.device=='COM63' and p.serial_number=='3C:0D:0D:6B:F5:8C' for p in comports()):
            raise OSError('未识别到 T22 COM63')
        code=source.read_text(encoding='utf-8').split('def serve():')[0]
        key='if addr == TMC_ADDR[0]:'
        if code.count(key)!=1:
            raise ValueError('驱动配置已变更')
        code=code.replace(key,'if addr in (0, 1):\n            chop &= ~15\n        elif addr == 2:')
        code=code.replace('or c != chop:', 'or c != chop or bool(c & 15) != (addr == 2):')
        port=SerialTransport('COM63',timeout=2)
        port.enter_raw_repl(soft_reset=False)
        port.exec_raw_no_follow('exec('+repr(code+session)+',globals().copy())')
        port.serial.write_timeout=0.15
        last=monotonic()
        poll()
    except Exception as e:
        fail(e)
root.after(200,connect)
root.mainloop()
