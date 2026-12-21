"""Local browser control: python -m host_control.linear_stage_debug --port COM21."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import queue
import threading
import time

from mpremote.transport_serial import SerialTransport


PAGE = r'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>滑台调试台</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#10151c;color:#e7edf5;font:15px system-ui,"Microsoft YaHei",sans-serif}main{max-width:1120px;margin:auto;padding:30px 24px}header{display:flex;justify-content:space-between;align-items:center;margin-bottom:26px}h1{font-size:27px;margin:4px 0}small,.muted{color:#98a7ba}.tag{color:#64e2bc;font-size:14px}.grid{display:grid;grid-template-columns:2fr 1fr;gap:18px}.panel{background:#19222e;border:1px solid #2b394b;border-radius:14px;padding:24px;margin-bottom:18px}h2{font-size:16px;margin:0 0 22px;color:#aebed0;font-weight:500}.position{font:600 44px ui-monospace,monospace;letter-spacing:-2px}.unit{font-size:15px;color:#98a7ba;letter-spacing:0}.track{height:68px;position:relative;margin:28px 0 0;border-bottom:8px solid #35455a}.carriage{position:absolute;bottom:-15px;width:34px;height:36px;background:#48d8b0;border:5px solid #134f47;border-radius:5px;transform:translateX(-50%);left:0}.range{width:100%;accent-color:#48d8b0;margin:22px 0 12px;cursor:grab}.ends,.row{display:flex;justify-content:space-between;align-items:center;gap:12px}.row{justify-content:flex-start;flex-wrap:wrap;margin-top:18px}input[type=number]{background:#101820;color:#fff;border:1px solid #45576c;border-radius:7px;padding:11px;width:145px;font:inherit}label{display:grid;gap:8px;font-size:13px;color:#b3c0d0}button{font:inherit;border:1px solid #4a5d73;border-radius:7px;background:#26374b;color:#ecf3ff;padding:12px 16px;cursor:pointer}button:hover{filter:brightness(1.15)}button:disabled{opacity:.4;cursor:default}.primary{background:#48d8b0;color:#08241d;border:0}.stop{width:100%;background:#d14e53;border:0;font-size:21px;font-weight:700;padding:18px;margin-top:22px}.sensor{padding:15px 0;border-bottom:1px solid #2c3a4b;display:flex;justify-content:space-between}.lamp{display:inline-block;width:10px;height:10px;border-radius:50%;background:#65748a;margin-right:9px}.lamp.on{background:#f8b74c;box-shadow:0 0 10px #f8b74c55}.sensor span:last-child{font-size:13px;color:#aab8cb}.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:22px}.metric{background:#121b25;padding:16px;border-radius:9px}.metric b{display:block;font:600 22px ui-monospace,monospace;margin-top:10px}progress{width:100%;height:10px;accent-color:#48d8b0;margin-top:20px}.notice{color:#f8c87b;min-height:22px;margin:12px 0}.error{color:#ff9696}footer{font-size:13px;color:#91a0b3;line-height:1.8}.value{font-family:ui-monospace,monospace}#connection{font-size:13px}.status{margin-top:12px;color:#64e2bc}.log{font-size:13px;color:#9eb0c6;min-height:26px;margin-top:15px}@media(max-width:800px){.grid{grid-template-columns:1fr}.metrics{grid-template-columns:1fr 1fr}.position{font-size:34px}}
</style><main>
<header><div><div class="tag">LINEAR STAGE / DEBUG</div><h1>滑台调试台</h1></div><div id="connection">正在连接…</div></header>
<div class="grid"><section><div class="panel"><h2>当前位置 · 指令脉冲</h2><div class="position"><span id="position">0</span> <span class="unit">pulse</span></div><div class="status" id="state">等待连接</div>
<div class="track"><div class="carriage" id="carriage"></div></div><input class="range" id="slider" type="range" min="0" max="600000" step="100" value="0" aria-label="拖动设定目标脉冲位置">
<div class="ends"><small>左侧原点 0</small><small>显示上限 <span id="maxLabel">600,000</span> pulse</small></div>
<div class="notice">拖动时预览目标，松开滑块即开始移动。</div>
<div class="row"><label>目标位置 / pulse<input id="target" type="number" min="0" step="100" value="0"></label><label>脉冲频率 / Hz<input id="frequency" type="number" min="50" max="8000" value="1000"></label><button class="primary" id="go">移动到目标</button></div>
<div class="row"><label>点动脉冲<input id="step" type="number" min="1" value="1000"></label><button id="left">← 向左</button><button id="right">向右 →</button><button id="zero">当前位置设为0</button></div>
<progress id="progress" max="1" value="0"></progress><div class="log" id="task">尚未开始运动</div>
<button class="stop" id="stop">停止运动 · 断开电源</button><div class="notice error" id="error"></div></div>
<div class="panel"><h2>实时反馈</h2><div class="metrics"><div class="metric">本次已发送<b id="sent">0</b></div><div class="metric">累计发送<b id="total">0</b></div><div class="metric">编码器计数<b id="encoder">0</b></div><div class="metric">本次编码器变化<b id="delta">0</b></div><div class="metric">相位跳变次数<b id="invalid">0</b></div><div class="metric">电源继电器<b id="relay">断开</b></div></div></div></section>
<aside><div class="panel"><h2>限位与原点信号</h2><div id="sensors"></div><p class="muted">黄色表示输入已触发。记录值为触发时的指令脉冲位置。</p></div><div class="panel"><h2>调试设置</h2><label>滑块显示范围 / pulse<input id="rangeMax" type="number" min="1" value="600000"></label><div class="row"><button id="applyRange">应用显示范围</button></div><p class="muted">显示范围不是实测行程。初始0点按你手动设置的最左端记录。</p><div id="watchdog" class="tag">编码器停变保护：200 ms</div></div><footer>位置按已发送脉冲累计，非编码器闭环定位。手动移动后，请重新设置0点。限位未触发时不会自动记录端点位置。</footer></aside></div></main>
<script>
const $=id=>document.getElementById(id),fmt=v=>Number(v||0).toLocaleString('zh-CN');let current=null,dragging=false;
async function command(action,data={}){try{const r=await fetch('/api/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...data})});const d=await r.json();if(!r.ok)throw Error(d.error);$('error').textContent='';}catch(e){$('error').textContent=e.message;}}
const frequency=()=>Number($('frequency').value);
function moveTo(target){command('move',{target,frequency_hz:frequency()});}
$('slider').oninput=()=>{dragging=true;$('target').value=$('slider').value;};
$('slider').onchange=()=>{dragging=false;moveTo(Number($('slider').value));};
$('go').onclick=()=>moveTo(Number($('target').value));
$('left').onclick=()=>command('jog',{pulses:-Number($('step').value),frequency_hz:frequency()});
$('right').onclick=()=>command('jog',{pulses:Number($('step').value),frequency_hz:frequency()});
$('zero').onclick=()=>command('zero');$('stop').onclick=()=>command('stop');
$('applyRange').onclick=()=>{const n=Number($('rangeMax').value);if(Number.isInteger(n)&&n>0){$('slider').max=n;$('maxLabel').textContent=fmt(n);}};
const names={idle:'待机',starting:'电源启动中',running:'运动中',complete:'指令已完成',stopped:'已停止',limit:'目标限位触发',opposite_limit:'另一端限位触发',encoder_stalled:'编码器停变，已停机',error:'运动异常，已停止'};
async function refresh(){try{const r=await fetch('/api/status');if(!r.ok)throw Error('状态读取失败');current=await r.json();const s=current.device||{},busy=current.busy;
$('connection').textContent=(current.connected?'已连接 ':'未连接 ')+current.port;$('position').textContent=fmt(current.position);$('state').textContent=names[s.state]||s.state||'等待连接';
for(const id of ['go','left','right','zero','slider'])$(id).disabled=busy||!current.connected;
if(!dragging&&!busy)$('slider').value=current.position;
$('carriage').style.left=Math.max(0,Math.min(100,current.position/Number($('slider').max)*100))+'%';
$('sent').textContent=fmt(s.pulses);$('total').textContent=fmt(current.total);$('encoder').textContent=fmt(s.encoder);$('delta').textContent=fmt(s.encoder_delta);$('invalid').textContent=s.encoder_invalid==null?'N/A':fmt(s.encoder_invalid);$('relay').textContent=s.relay_on?'吸合':'断开';
$('progress').max=s.requested_pulses||1;$('progress').value=s.pulses||0;$('task').textContent=`本次 ${fmt(s.pulses)} / ${fmt(s.requested_pulses)} pulse`;
$('watchdog').textContent='编码器停变保护：'+(s.encoder_timeout_ms||200)+' ms';
$('sensors').innerHTML=[['left','左限位'],['home','中位'],['right','右限位']].map(([k,n])=>`<div class="sensor"><div><i class="lamp ${s.inputs?.[k]?'on':''}"></i>${n}</div><span>${s.inputs?.[k]?'已触发':'未触发'} · ${current.limits[k]===null?'—':fmt(current.limits[k])+' pulse'}</span></div>`).join('');
if(current.error)$('error').textContent=current.error;
}catch(e){$('connection').textContent='连接中断';$('error').textContent=e.message;for(const id of ['go','left','right','zero','slider'])$(id).disabled=true;}finally{setTimeout(refresh,250);}}
refresh();window.addEventListener('keydown',e=>{if(e.code==='Escape')command('stop');});
</script></html>'''


class StageSession:
    def __init__(self, port):
        self.port = port
        self.transport = None
        self.commands = queue.Queue()
        self.lock = threading.Lock()
        self.moving = False
        self.closing = False
        self.interrupted = threading.Event()
        self.connected = False
        self.reserved = False
        self.position = 0
        self.total = 0
        self.device = {}
        self.limits = dict.fromkeys(('left', 'home', 'right'))
        self.error = ''
        self.buffer = b''
        self.base = 0
        self.sign = 1
        self.previous = {}
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def snapshot(self):
        with self.lock:
            return {'port': self.port, 'connected': self.connected,
                    'busy': self.reserved, 'position': self.position,
                    'total': self.total, 'device': self.device.copy(),
                    'limits': self.limits.copy(), 'error': self.error}

    def consume(self, data):
        self.buffer += data
        while b'\n' in self.buffer:
            line, self.buffer = self.buffer.split(b'\n', 1)
            if not line.startswith(b'STAGE '):
                continue
            status = json.loads(line[6:])
            with self.lock:
                self.device = status
                if self.reserved and (self.moving or status['busy']):
                    self.position = self.base + self.sign * status['pulses']
                    if not self.moving and self.interrupted.is_set():
                        self.transport.serial.write(b'\x03')
                    self.moving = status['busy']
                for key, active in status['inputs'].items():
                    if active and not self.previous.get(key):
                        self.limits[key] = self.position
                self.previous = status['inputs'].copy()

    def execute(self, code):
        self.buffer = b''
        self.transport.exec(code, data_consumer=self.consume)

    def command(self, request):
        action = request['action']
        with self.lock:
            if action == 'stop':
                if self.moving and not self.interrupted.is_set():
                    self.transport.serial.write(b'\x03')
                self.interrupted.set()
                return
            if not self.connected or self.closing:
                raise ValueError('串口尚未连接')
            if self.reserved:
                raise ValueError('正在运动，请先停止')
            if action == 'zero':
                self.position = 0
                self.limits = dict.fromkeys(self.limits)
                return
            if action not in ('move', 'jog'):
                raise ValueError('未知指令')
            target = request.get('target') if action == 'move' else self.position + request['pulses']
            frequency = request.get('frequency_hz', 1000)
            if type(target) is not int or target < 0:
                raise ValueError('目标脉冲位置必须为非负整数')
            if type(frequency) is not int or not 50 <= frequency <= 8000:
                raise ValueError('频率范围为50～8000Hz')
            if target == self.position:
                return
            self.reserved = True
            self.interrupted.clear()
            self.error = ''
            self.commands.put((target, frequency))

    def run(self):
        try:
            self.transport = SerialTransport(self.port, timeout=1)
            self.transport.enter_raw_repl(soft_reset=False)
            self.transport.exec("import sys,os,time,json; print(sys.implementation._machine)")
            self.transport.exec("if 'stage' in globals(): stage.deinit()")
            self.transport.exec("if 'linear_stage' not in os.listdir(): os.mkdir('linear_stage')")
            source = Path(__file__).resolve().parents[1] / 'drivers/micropython/linear_stage'
            for filename in ('controller.py', '__init__.py'):
                self.transport.fs_writefile('linear_stage/' + filename, (source / filename).read_bytes())
            self.execute("sys.modules.pop('linear_stage.controller',None); sys.modules.pop('linear_stage',None); from linear_stage import LinearStage; stage=LinearStage(); print('STAGE '+json.dumps(stage.get_status()))")
            with self.lock:
                self.connected = True
            while not self.closing:
                try:
                    target, frequency = self.commands.get(timeout=.25)
                except queue.Empty:
                    self.execute("print('STAGE '+json.dumps(stage.get_status()))")
                    continue
                with self.lock:
                    if self.closing or self.interrupted.is_set():
                        self.reserved = False
                        continue
                    self.base = self.position
                    self.sign = 1 if target > self.position else -1
                pulses = abs(target - self.base)
                direction = 0 if self.sign == 1 else 1
                code = """try:
 stage.start_move(%d,dir=%d,frequency_hz=%d)
 print('STAGE '+json.dumps(stage.get_status()))
 last_report=time.ticks_ms()
 while stage.update():
  if time.ticks_diff(time.ticks_ms(),last_report)>=100:
   print('STAGE '+json.dumps(stage.get_status()));last_report=time.ticks_ms()
  time.sleep_us(50)
except KeyboardInterrupt:
 stage.stop()
finally:
 if stage.busy: stage.stop()
 print('STAGE '+json.dumps(stage.get_status()))
""" % (pulses, direction, frequency)
                try:
                    self.execute(code)
                except Exception as exc:
                    self.execute("stage.stop(); print('STAGE '+json.dumps(stage.get_status()))")
                    if not self.interrupted.is_set():
                        with self.lock:
                            self.error = str(exc)
                finally:
                    with self.lock:
                        self.total += abs(self.position - self.base)
                        self.moving = False
                        self.reserved = False
        except Exception as exc:
            with self.lock:
                self.error = str(exc)
                self.connected = False
                self.reserved = False
        finally:
            if self.transport is not None:
                try:
                    self.transport.exec("if 'stage' in globals(): stage.deinit()")
                finally:
                    try:
                        self.transport.exit_raw_repl()
                    finally:
                        self.transport.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', default='COM21')
    parser.add_argument('--http-port', type=int, default=8772)
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, content_type='application/json'):
            data = body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/':
                self.reply(200, PAGE, 'text/html')
            elif self.path == '/api/status':
                self.reply(200, json.dumps(session.snapshot(), ensure_ascii=False))
            else:
                self.reply(404, '{}')

        def do_POST(self):
            if self.path != '/api/command':
                self.reply(404, '{}')
                return
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host', ''):
                self.reply(403, '{"error":"不允许跨站控制"}')
                return
            try:
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                session.command(request)
                self.reply(200, '{"ok":true}')
            except (ValueError, KeyError, TypeError) as exc:
                self.reply(400, json.dumps({'error': str(exc)}, ensure_ascii=False))

    server = ThreadingHTTPServer(('127.0.0.1', args.http_port), Handler)
    session = StageSession(args.port)
    print('http://127.0.0.1:%d' % args.http_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        session.closing = True
        try:
            session.command({'action': 'stop'})
        finally:
            server.server_close()
            session.worker.join()


if __name__ == '__main__':
    main()
