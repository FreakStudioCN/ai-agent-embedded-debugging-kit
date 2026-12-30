"""T22 single-axis homing panel. The session runs in RAM only."""
import tkinter as tk
import ctypes
import json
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
AXES=((1,-3200,3200,200),)*3
SEEK=[None]*3
axis=-1

def single(a, i, hz, offset):
    yield from a._seek_group((i,), hz)
    yield from a._leave_switch(i, offset)

def panel():
    global axis
    poll=select.poll()
    poll.register(sys.stdin,select.POLLIN)
    a=Arm()
    a._off('locked')
    beat=last=renew=ticks_ms()
    frame=''
    seq=0
    stage='idle'
    try:
        while True:
            now=ticks_ms()
            if ticks_diff(now,beat)>500:
                break
            if poll.poll(0):
                c=sys.stdin.read(1)
                if not c or c=='q':
                    break
                if c in '0123456789,-' and len(frame)<15 and a.job is None:
                    frame+=c
                    continue
                if c in '.+' and not frame:
                    beat=now
                    if c=='+':
                        renew=now
                else:
                    seq+=1
                    if c=='!':
                        a._off('stop')
                    elif c=='s':
                        if a.job is not None:
                            a._off('cancel')
                    elif c=='r' and a.state=='fault':
                        a.command('RESET')
                        stage='idle'
                    elif c=='h' and a.state=='stopped' and ticks_diff(now,beat)<180:
                        axis,budget,offset,hz=map(int,frame.split(','))
                        if not (0<=axis<3 and 1<=abs(budget)<=3200 and 1<=offset<=64 and 20<=hz<=200):
                            raise ValueError('range')
                        SEEK[axis]=(budget,2500+65*(abs(budget)+offset))
                        renew=start=now
                        stage='power'
                        if a.command('M17')!='accepted':
                            a._off('start')
                    else:
                        a._off('command')
                    frame=''
            if a.job is not None:
                if ticks_diff(now,renew)>180:
                    a._off('heartbeat')
                elif ticks_diff(now,start)>SEEK[axis][1]+2000:
                    a._off('home_timeout')
            reply=a.update()
            if a.enabled and a.job is None:
                if reply=='ok' and stage=='power':
                    stage='seek'
                    a._start_path(single(a, axis, hz, offset))
                elif reply=='ok' and a.state=='done' and not a.trip:
                    a._off()
                    stage='done'
                    print('HOME', 'XYZ'[axis], 1 if budget>0 else -1)
                else:
                    a._off('motion')
            if a.home_axis>=0 and not a.approach:
                stage='back'
            if ticks_diff(now,last)>=90:
                last=now
                print('@',a.state,a.live,stage,seq,a.reason or '-')
            sleep_ms(1)
    finally:
        a._off()
        for p in a.inputs:
            p.irq(handler=None)
try:
    panel()
finally:
    CONFIRMED=False
    axis=-1
"""

root=tk.Tk()
root.title('T22  |  单轴回零')
root.configure(bg='#f2f5fa')
root.resizable(False,False)
font='Microsoft YaHei UI'
def label(text,size=11,color='#243955'):
    w=tk.Label(root,text=text,font=(font,size),bg='#f2f5fa',fg=color)
    w.pack(pady=5)
    return w

label('单轴回零    ·    限位试找',17)
label('仅所选轴通电    /    触发后以 20 Hz 反向回退    /    不写入坐标')
status=label('正在连接',13)
limits=label('正在读取限位')
names=('X 小臂','Y 大臂','Z 底座')
record=Path(__file__).with_name('home_directions.json')
saved={}
try:
    data=json.loads(record.read_text(encoding='utf-8'))
    if isinstance(data,dict):
        saved={k:v for k,v in data.items() if k in ('X','Y','Z') and type(v) is int and abs(v)==1}
except FileNotFoundError:
    pass
except (OSError,ValueError):
    label('原方向记录无法读取，请重新核对方向。',10,'#ad2339')
directions=[tk.IntVar(value=saved.get(k,0)) for k in 'XYZ']
records=[]
def show_direction(k):
    return {1:'回零  + 原向',-1:'回零  − 反向',0:'未记录'}[saved.get(k,0)]

def remember(k,sign):
    if k not in ('X','Y','Z') or sign not in (-1,1):
        return
    updated=dict(saved)
    updated[k]=sign
    try:
        tmp=record.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(updated,indent=2),encoding='utf-8')
        tmp.replace(record)
    except OSError as exc:
        hint.config(text=f'{k} 方向保存失败 {exc}',fg='#ad2339')
        return
    saved.update(updated)
    records['XYZ'.index(k)].config(text=show_direction(k))
    hint.config(text=f'{k} 轴已记录 · {show_direction(k)}',fg='#176960')
buttons=[]
controls=[]
bar=tk.Frame(root,bg='#f2f5fa')
bar.pack(pady=8)
size=tk.StringVar(value='64')
offset=tk.StringVar(value='8')
speed=tk.StringVar(value='20')
for i,(name,var) in enumerate((('最多寻找  1–3200 微步',size),('触发后回退  1–64 微步',offset),('寻找速度  20–200 Hz',speed))):
    tk.Label(bar,text=name,font=(font,11),bg='#f2f5fa').grid(row=0,column=i,padx=15)
    w=tk.Entry(bar,textvariable=var,width=15,justify='center',font=(font,14))
    w.grid(row=1,column=i)
    controls.append(w)
hint=label('请逐轴选择方向。Z 原方向与点动台的原向一致。',10)
armed=tk.BooleanVar()
check=tk.Checkbutton(root,text='已支撑双臂，运动区无人，可随时切断 12V',variable=armed,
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
    for i,b in enumerate(buttons):
        ok=ready and directions[i].get()!=0
        b.config(state='normal' if ok or b is holding else 'disabled')
    for w in controls:
        w.config(state='disabled' if holding or state=='busy' or pending else 'normal')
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

def home(i):
    global holding
    if state!='stopped' or not armed.get() or pending or holding or not mouse(left)&0x8000:
        return
    sign=directions[i].get()
    if not sign:
        return
    try:
        n=int(size.get())
        back=int(offset.get())
        hz=int(speed.get())
        if not 1<=n<=3200 or not 1<=back<=64 or not 20<=hz<=200:
            raise ValueError
    except ValueError:
        hint.config(text='请输入整数，寻找 1–3200，回退 1–64，速度 20–200 Hz',fg='#ad2339')
        return
    holding=buttons[i]
    hint.config(text=f"{names[i]}  {'原向' if sign>0 else '反向'}  {hz} Hz，最多 {n} 步，回退 {back} 步",fg='#243955')
    send(f'{i},{sign*n},{back},{hz}h'.encode())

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

for i,name in enumerate(names):
    tk.Label(row,text=name,font=(font,12),bg='#f2f5fa').grid(row=i,column=0,padx=12)
    for j,sign in enumerate((1,-1)):
        w=tk.Radiobutton(row,text=('原向 +','反向 −')[j],variable=directions[i],value=sign,
                         font=(font,11),bg='#f2f5fa',command=refresh)
        w.grid(row=i,column=j+1,padx=6)
        controls.append(w)
    b=button(row,'按住找 '+name[0]+' 限位',None,'#176960',16)
    b.grid(row=i,column=3,pady=4,padx=10)
    buttons.append(b)
    saved_label=tk.Label(row,text=show_direction(name[0]),width=12,font=(font,11),bg='#f2f5fa',fg='#176960')
    saved_label.grid(row=i,column=4)
    records.append(saved_label)
    b.bind('<ButtonPress-1>',lambda e,i=i:home(i))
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
label('三路均正常后才可解除停止。按住直到回退完成，松手中止。',10)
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
            if line.startswith(b'HOME '):
                _,key,sign=line.decode().split()
                remember(key,int(sign))
                continue
            if not line.startswith(b'@ '):
                continue
            _,state,mask,stage,ack,reason=line.decode().split()
            seq=int(ack)
            last=now
            if state=='fault':
                armed.set(False)
                holding=False
            if seq>=pending:
                pending=False
                if state=='stopped':
                    holding=False
            fault={'locked':'启动锁定，请检查后解除','limit_or_wire':'限位触发或断线','stop':'已停止',
                   'home_contact':'未找到稳定触点','home_wire':'回退后未释放','cancel':'已中止',
                   'home_timeout':'寻找超时','heartbeat':'按住信号中断'}
            phase={'idle':'就绪','power':'驱动准备中','seek':'正在找限位','back':'回退并检查释放','done':'触发并释放成功'}
            title=fault.get(reason,reason) if state=='fault' else phase[stage]
            live=''.join('XYZ'[i] for i in range(3) if int(mask)&(1<<i)) or '无'
            root.title('T22 | 单轴回零 · '+title+' · 当前触发 '+live)
            status.config(text=title,fg='#ad2339' if state=='fault' else '#176960')
            limits.config(text='     '.join(name+(' 触发/断线' if int(mask)&(1<<i) else ' 正常')
                                            for i,name in enumerate(('X 小臂','Y 大臂','Z 底座'))))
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
        code=code.replace(key,'if addr != axis:\n            chop &= ~15\n        else:')
        code=code.replace('or c != chop:', 'or c != chop or bool(c & 15) != (addr == axis):')
        if 'def _seek_group(' not in code or 'bool(c & 15) != (addr == axis)' not in code:
            raise ValueError('回零程序已变更')
        port=SerialTransport('COM63',timeout=2)
        port.enter_raw_repl(soft_reset=False)
        _,error=port.exec_raw('import gc; gc.collect()')
        if error:
            raise OSError(error)
        port.exec_raw_no_follow(code+session)
        port.serial.write_timeout=0.15
        last=monotonic()
        poll()
    except Exception as e:
        fail(e)
root.after(200,connect)
root.mainloop()
