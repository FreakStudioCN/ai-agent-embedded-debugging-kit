"""T22 switch-referenced joint adjustment, USB RAM session."""
import ctypes
import json
import sys
import tkinter as tk
from pathlib import Path
from time import monotonic
from serial.tools.list_ports import comports
from mpremote.transport_serial import SerialTransport

source=Path(__file__).resolve().parents[2] / "firmware/observer_arm/arm.py"
record=Path(__file__).with_name('reset_steps.json')
session="""
import machine
if (machine.unique_id().hex()!='3c0d0d6bf58c' or Pin(8)()!=1 or Pin(10)()!=0
        or HOME_DIR!=(1,-1,-1) or HOME_BACKOFF!=256):
    raise OSError('check board')
POWER_DELAY_MS=500
AXES=((1,-float('inf'),0,200),(1,0,float('inf'),200),(1,0,float('inf'),200))
def reset_panel():
    global CONFIRMED
    CONFIRMED=True
    try:
        a=Arm()
    finally:
        CONFIRMED=False
    try:
        poll=select.poll()
        poll.register(sys.stdin,select.POLLIN)
        beat=report=renew=ticks_ms()
        phase='idle'
        frame=''
        seq=0
        hold=False
        while True:
            now=ticks_ms()
            if ticks_diff(now,beat)>450:
                break
            if poll.poll(0):
                c=sys.stdin.read(1)
                if not c or c=='q':
                    break
                if c in '0123456789,-' and len(frame)<36 and a.job is None:
                    frame+=c
                    continue
                if c in '.+' and not frame:
                    beat=now
                    if c=='+' and hold:
                        renew=now
                else:
                    seq+=1
                    if c=='!':
                        a._off('stop')
                    elif c=='s':
                        if phase=='jog' and a.job is not None:
                            a.command('STOP')
                        hold=False
                    elif c=='r' and a.state=='fault':
                        a.command('RESET')
                        phase='idle'
                    elif c=='f' and phase=='idle' and a.state=='stopped' and ticks_diff(now,beat)<200:
                        goal=tuple(map(int,frame.split(','))) if frame else None
                        if goal and (len(goal)!=3 or min(goal)<1):
                            raise ValueError('steps')
                        start=now
                        phase='power'
                        if a.command('M17')!='accepted':
                            a._off('enable')
                    elif c in 'mh' and phase=='ready' and ticks_diff(now,beat)<200:
                        i,n,hz=map(int,frame.split(','))
                        if not 0<=i<3 or not 1<=abs(n)<=3200 or not 20<=hz<=200:
                            raise ValueError('jog')
                        delta=[0,0,0]
                        delta[i]=-HOME_DIR[i]*n
                        if abs(a.pos[i])+n<1 or a._move(delta,hz)!='accepted':
                            a._off('travel')
                        else:
                            phase='jog'
                            hold=c=='h'
                            renew=start=now
                    else:
                        a._off('command')
                    frame=''
            if hold and ticks_diff(now,renew)>180:
                a._off('heartbeat')
            if a.job is not None and ticks_diff(now,start)>350000:
                a._off('timeout')
            result=a.update()
            if a.state=='fault':
                phase='fault'
                hold=False
            elif a.enabled and a.job is None:
                if phase=='power':
                    phase='home'
                    if a.home_switches(goal)!='accepted':
                        a._off('home')
                elif phase in ('home','jog'):
                    if None in a.pos or a.trip:
                        a._off('reference')
                    else:
                        phase='ready'
                        hold=False
            if ticks_diff(now,report)>=100:
                report=now
                stage=phase
                if phase=='home' and a.home_axis>=0:
                    stage='XYZ'[a.home_axis]+('seek' if a.approach else 'back')
                values=[str(abs(p)) if p is not None else '-' for p in a.pos]
                print('@',stage,a.live,seq,a.reason or '-',','.join(values))
            sleep_ms(1)
    finally:
        a._off()
        for p in a.inputs:
            p.irq(handler=None)
reset_panel()
"""

root=tk.Tk()
root.title('T22 | 复位位置标定')
root.configure(bg='#edf2f6')
root.resizable(False,False)
font='Microsoft YaHei UI'
def label(parent,text,size=11,color='#203b54'):
    return tk.Label(parent,text=text,font=(font,size),bg='#edf2f6',fg=color)
def button(parent,text,cb,width=12,color='#1e6179'):
    return tk.Button(parent,text=text,command=cb,width=width,bg=color,fg='white',
                     font=(font,11,'bold'),relief='flat',pady=7,takefocus=False)
label(root,'三轴复位位置标定',17).pack(pady=8)
status=label(root,'连接 COM63 中',13)
status.pack()
limits=label(root,'等待限位状态')
limits.pack(pady=4)
label(root,'触发点为 0，自动回退 256 步已计入。保持通电，勿手动扳动。').pack()
bar=tk.Frame(root,bg='#edf2f6')
bar.pack(pady=8)
size=tk.StringVar(value='32')
speed=tk.StringVar(value='50')
for k,(name,var) in enumerate((('定步微步数 1–3200',size),('速度 20–200 Hz',speed))):
    label(bar,name).grid(row=0,column=2*k,padx=8)
    tk.Entry(bar,width=7,textvariable=var,font=(font,13),justify='center').grid(row=0,column=2*k+1)
table=tk.Frame(root,bg='#edf2f6')
table.pack(padx=12,pady=5)
for j,title in enumerate(('关节','距限位步数','定步 −','定步 +','按住 −','按住 +')):
    label(table,title).grid(row=0,column=j,padx=6)
port=None
last=beat=0
phase='offline'
seq=pending=0
holding=None
buf=b''
pos=['-']*3
mouse=ctypes.windll.user32.GetAsyncKeyState
left=2 if ctypes.windll.user32.GetSystemMetrics(23) else 1
auto=sys.argv[1:]==['--find-once']
buttons=[]
counts=[]
def load_steps():
    try:
        d=json.loads(record.read_text(encoding='utf8'))
        values=[d['steps'][k] for k in 'XYZ']
        if d['home_dir']==[1,-1,-1] and d['microsteps']==16 and all(type(v)is int and v>=1 for v in values):
            return values
    except (OSError,ValueError,KeyError,TypeError):
        pass
saved=load_steps()
def refresh():
    ready=phase=='ready' and not pending and holding is None
    for b in buttons:
        b.config(state='normal' if ready or b is holding else 'disabled')
    save.config(state='normal' if ready else 'disabled')
    find.config(state='normal' if phase=='idle' and not pending else 'disabled')
    restore.config(state='normal' if phase=='idle' and not pending and saved else 'disabled')
    reset.config(state='normal' if phase=='fault' and not pending else 'disabled')
def disconnect(msg):
    global port,phase,holding
    phase='offline'
    holding=None
    if port:
        try:
            port.serial.write(b'q')
        except Exception:
            pass
        port.close()
        port=None
    refresh()
    root.title('T22 | 连接停止 '+str(msg)[-75:])
    status.config(text='已断开，请切断 12V',fg='#aa2030')
    limits.config(text=str(msg)[-85:])
def send(data):
    global pending
    if port:
        try:
            port.serial.write(data)
            pending=max(seq,pending)+1
            refresh()
        except Exception as e:
            disconnect(e)
def jog(i,d,b=None):
    global holding
    if phase!='ready' or pending or holding is not None:
        return
    try:
        hz=int(speed.get())
        room=3200 if d>0 else min(3200,int(pos[i])-1)
        n=room if b else int(size.get())
        if not 1<=n<=room or not 20<=hz<=200:
            raise ValueError
    except ValueError:
        hint.config(text='单次 1–3200 微步，速度 20–200 Hz，靠近时至少保留 1 步')
        return
    if b and not mouse(left)&0x8000:
        return
    holding=b
    hint.config(text='松开按住按钮即停。调整完三轴后点击保存。')
    send(f"{i},{d*n},{hz}{'h' if b else 'm'}".encode())
def release(event=None):
    global holding
    if holding:
        holding=None
        send(b's')
def stop(event=None):
    global holding,auto
    auto=False
    holding=None
    send(b'!')
def store_steps():
    global saved
    if phase!='ready' or holding or pending:
        return
    values=list(map(int,pos))
    data=dict(home_dir=[1,-1,-1],microsteps=16,steps=dict(zip('XYZ',values)))
    tmp=record.with_suffix('.json.tmp')
    try:
        tmp.write_text(json.dumps(data,indent=2),encoding='utf8')
        tmp.replace(record)
    except OSError as e:
        hint.config(text='保存失败 '+str(e))
        return
    saved=values
    show_saved()
    hint.config(text='已保存至 reset_steps.json，关闭窗口会断开继电器。')
def show_saved():
    summary.config(text='已保存    X %d    Y %d    Z %d'%tuple(saved) if saved else '尚未保存复位位置')

for i,name in enumerate(('X 小臂','Y 大臂','Z 底座')):
    label(table,name,12).grid(row=i+1,column=0,padx=5)
    count=label(table,'—',15,'#176960')
    counts.append(count)
    count.grid(row=i+1,column=1)
    for j,d in enumerate((-1,1,-1,1)):
        b=button(table,'靠近限位' if d<0 else '远离限位',None,10,'#275a80' if d<0 else '#176960')
        b.grid(row=i+1,column=j+2,padx=4,pady=5)
        buttons.append(b)
        if j<2:
            b.config(command=lambda i=i,d=d:jog(i,d))
        else:
            b.bind('<ButtonPress-1>',lambda e,i=i,d=d:jog(i,d,e.widget))
            b.bind('<Leave>',release)
hint=label(root,'找限位完成后按关节调整，确认姿态再保存。',10)
hint.pack(pady=5)
summary=label(root,'')
summary.pack()
show_saved()
save=button(root,'保存当前三轴复位步数',store_steps,38,'#176960')
save.pack(pady=6)
row=tk.Frame(root,bg='#edf2f6')
row.pack()
find=button(row,'三轴找限位',lambda:send(b'f'),15)
restore=button(row,'找限位并到已存位置',lambda:send((','.join(map(str,saved))+'f').encode()),19)
reset=button(row,'清除故障',lambda:send(b'r'),12)
for b in (find,restore,reset):
    b.pack(side='left',padx=5)
button(root,'Esc   停止并断电 · 计数失效',stop,42,'#b22b3a').pack(pady=10)
label(root,'计数按已完成脉冲计算。断电后需重新找限位，紧急时直接切断 12V。',10).pack(pady=4)
root.bind_all('<ButtonRelease-1>',release)
root.bind('<Escape>',stop)
root.bind('<FocusOut>',lambda e:release() if e.widget==root else None)
root.protocol('WM_DELETE_WINDOW',lambda:(disconnect('close'),root.destroy()))
refresh()
def poll():
    global last,beat,buf,phase,pos,seq,pending,holding,auto
    if not port:
        return
    try:
        now=monotonic()
        if now-last>0.7:
            raise OSError('无板端应答 '+repr(buf[-64:]))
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
            _,phase,mask,ack,reason,steps=line.decode().split()
            pos=steps.split(',')
            seq=int(ack)
            last=now
            if seq>=pending:
                pending=0
                if phase=='ready':
                    holding=None
            if phase=='fault':
                holding=None
                auto=False
            for w,p in zip(counts,pos):
                w.config(text=p)
            label_text={'idle':'驱动关闭','power':'准备中','home':'自动定位','ready':'手动调整 · 保持通电',
                        'jog':'调整中','fault':'故障停机 '+reason}.get(phase)
            if not label_text:
                label_text=phase[0]+(' 找限位' if phase.endswith('seek') else ' 回退')
            live=''.join(k for i,k in enumerate('XYZ') if int(mask)&(1<<i)) or '无'
            root.title('T22 | '+label_text+' | '+steps+' | 触发 '+live)
            status.config(text=label_text,fg='#aa2030' if phase=='fault' else '#176960')
            limits.config(text='当前触发或断线    '+live)
            refresh()
            if auto and phase=='idle' and not pending:
                auto=False
                send(b'f')
        root.after(20,poll)
    except Exception as e:
        disconnect(e)
def connect():
    global port,last
    try:
        if not any(p.device=='COM63' and p.serial_number=='3C:0D:0D:6B:F5:8C' for p in comports()):
            raise OSError('未找到控制板')
        code=source.read_text(encoding='utf8').split('def serve():')[0]
        key='if addr == TMC_ADDR[0]:'
        if code.count(key)!=1:
            raise ValueError('检查驱动配置')
        code=code.replace(key,'if addr in (0,1,2):').replace('or c != chop:', 'or c != chop or not (c & 15):')
        port=SerialTransport('COM63',timeout=2)
        port.enter_raw_repl(soft_reset=False)
        _,err=port.exec_raw('import gc; gc.collect()')
        if err:
            raise OSError(err)
        port.exec_raw_no_follow(code+session)
        port.serial.write_timeout=0.15
        last=monotonic()
        poll()
    except Exception as e:
        disconnect(e)
root.after(200,connect)
root.mainloop()
