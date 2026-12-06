# -*- coding: utf-8 -*-
"""
GPU 模式切换控制台 (localhost:8199) — 脱离会话托管, 专为"切换会杀死会话自身模型"问题设计

两种模式 (RTX 5090 32GB 显存互斥):
  Qwen 模式     = 停 ComfyUI -> 起 Ollama -> 预热加载 qwen4-uncensored (keep_alive 2h)
  ComfyUI 模式  = 停 Ollama -> 计划任务拉起 ComfyUI_H3 -> 等 8188 就绪

路由:
  GET  /                  控制台页面
  GET  /api/status        JSON: 模式/服务健康/显存
  POST /api/switch/qwen   切到 Qwen 模式 (同步, 约 40-60s)
  POST /api/switch/comfyui 切到 ComfyUI 模式 (同步, 约 30-60s)
"""
import json, os, time, subprocess, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8199
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: 防止每次 nvidia-smi/netstat 调用弹出终端窗口
OLLAMA = r'C:\Users\Administrator\AppData\Local\Programs\Ollama\ollama.exe'
OLLAMA_BASE = 'http://127.0.0.1:11434'
COMFY_BASE = 'http://127.0.0.1:8188'
TASK_NAME = 'ComfyUI_H3'
MODEL = 'qwen4-uncensored'
COMFY_PORT = 8188

_switch_lock = threading.Lock()
_status_lock = threading.Lock()


def http_json(url, payload=None, timeout=5):
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(url, data=data,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))

def gpu_used_mib():
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=memory.used',
                              '--format=csv,noheader,nounits'],
                             capture_output=True, timeout=10,
                             creationflags=NO_WINDOW).stdout
        return int(out.decode().strip().splitlines()[0])
    except Exception:
        return None

def pid_on_port(port):
    try:
        raw = subprocess.run(['netstat', '-ano', '-p', 'TCP'],
                             capture_output=True, timeout=15,
                             creationflags=NO_WINDOW).stdout
        out = raw.decode('utf-8', errors='replace')
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[3] == 'LISTENING' \
               and parts[1].endswith(f':{port}'):
                return int(parts[4])
    except Exception:
        pass
    return None

def _http_ok(url, timeout=3):
    try:
        http_json(url, timeout=timeout)
        return True
    except Exception:
        return False

def get_status():
    """完整探测 (仅由后台轮询线程与切换流程调用, 不在 HTTP 请求线程里执行)"""
    st = {'ollama': False, 'qwen_loaded': False, 'comfyui': False,
          'gpu_used': gpu_used_mib(), 'gpu_total': 32607, 'switching': False}
    st['ollama'] = _http_ok(OLLAMA_BASE + '/api/version')
    if st['ollama']:
        try:
            ps = http_json(OLLAMA_BASE + '/api/ps', timeout=3)
            st['qwen_loaded'] = any(MODEL in m.get('model', '') for m in ps.get('models', []))
        except Exception:
            pass
    st['comfyui'] = _http_ok(COMFY_BASE + '/system_stats')
    # 端口兜底: 生成期间 HTTP 可能超时, 但 8188 仍在监听 = 进程活着
    if not st['comfyui'] and pid_on_port(COMFY_PORT):
        st['comfyui'] = True
    if st['qwen_loaded']:
        st['mode'] = 'qwen'
    elif st['comfyui']:
        st['mode'] = 'comfyui'
    elif st['ollama']:
        st['mode'] = 'ollama_idle'
    else:
        st['mode'] = 'idle'
    return st

# 后台轮询: HTTP 请求只读缓存, 永远不会因探测超时而卡住
_poll = {'st': None, 'ts': 0.0}
POLL_INTERVAL = 3

def _poll_loop():
    while True:
        try:
            st = get_status()
            with _status_lock:
                _poll['st'] = st
                _poll['ts'] = time.time()
        except Exception:
            pass
        time.sleep(POLL_INTERVAL)

def status_json():
    """页面入口: 立即返回后台最近一次结果; 超过 15s 未更新则标记 stale"""
    with _status_lock:
        st, ts = _poll['st'], _poll['ts']
    if st is None:
        return json.dumps({'mode': 'starting', 'stale': True})
    out = dict(st)
    age = time.time() - ts
    out['age'] = round(age, 1)
    out['stale'] = age > 15
    return json.dumps(out)

def stop_comfyui():
    subprocess.run(['schtasks', '/End', '/TN', TASK_NAME],
                   capture_output=True, timeout=15, creationflags=NO_WINDOW)
    for _ in range(10):
        try:
            http_json(COMFY_BASE + '/system_stats', timeout=2)
        except Exception:
            return True
        time.sleep(2)
    pid = pid_on_port(COMFY_PORT)
    if pid:
        subprocess.run(['taskkill', '/F', '/PID', str(pid), '/T'],
                       capture_output=True, timeout=15, creationflags=NO_WINDOW)
        time.sleep(3)
    try:
        http_json(COMFY_BASE + '/system_stats', timeout=2)
        return False
    except Exception:
        return True

def stop_ollama():
    for img in ('ollama app.exe', 'ollama.exe', 'llama-server.exe'):
        subprocess.run(['taskkill', '/F', '/IM', img], capture_output=True,
                       timeout=15, creationflags=NO_WINDOW)
    time.sleep(2)

def spawn_serve_detached():
    DETACHED = 0x00000008 | 0x00000200
    return subprocess.Popen([OLLAMA, 'serve'], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=DETACHED)

def switch_to_qwen():
    """停 ComfyUI -> 起 Ollama -> 预热加载 qwen (keep_alive 2h)"""
    if not stop_comfyui():
        raise RuntimeError('ComfyUI 无法停止 (端口 8188 残留)')
    try:
        http_json(OLLAMA_BASE + '/api/version', timeout=3)
    except Exception:
        spawn_serve_detached()
        for _ in range(30):
            time.sleep(1)
            try:
                http_json(OLLAMA_BASE + '/api/version', timeout=2)
                break
            except Exception:
                pass
        else:
            raise RuntimeError('Ollama serve 30s 未就绪')
    # 预热加载 (约 20-60s), keep_alive 2h 防止 5 分钟后自动卸载
    http_json(OLLAMA_BASE + '/api/generate',
              payload={'model': MODEL, 'prompt': 'hi', 'stream': False,
                       'keep_alive': '2h',
                       'options': {'num_ctx': 8192}}, timeout=300)
    ps = http_json(OLLAMA_BASE + '/api/ps', timeout=5)
    if not any(MODEL in model.get('model', '') for model in ps.get('models', [])):
        raise RuntimeError(f'{MODEL} 预热后未驻留显存')
    return True

def switch_to_comfyui():
    """停 Ollama -> 计划任务拉起 ComfyUI -> 等就绪"""
    stop_ollama()
    subprocess.run(['schtasks', '/Run', '/TN', TASK_NAME],
                   capture_output=True, timeout=15, creationflags=NO_WINDOW)
    for _ in range(60):
        time.sleep(3)
        try:
            http_json(COMFY_BASE + '/system_stats', timeout=3)
            return True
        except Exception:
            pass
    raise RuntimeError('ComfyUI 180s 未就绪, 检查 comfyui_task.log')

PAGE = '''<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>GPU 切换 · Qwen4 无审查版 / ComfyUI H3</title>
<style>
  :root { color-scheme: dark; }
  body { font-family: "Segoe UI", "Microsoft YaHei", sans-serif; background:#14161a;
         color:#e8eaed; margin:0; padding:32px; max-width:560px; margin:auto; }
  h1 { font-size:20px; margin:0 0 20px; }
  .card { background:#1e2128; border:1px solid #2d313a; border-radius:12px;
          padding:20px; margin-bottom:16px; }
  .status { display:flex; justify-content:space-between; padding:6px 0; font-size:14px; }
  .ok { color:#5dd46f; } .bad { color:#e05d5d; } .muted { color:#9aa0a6; }
  .mode { font-size:24px; font-weight:600; margin:4px 0 16px; }
  button { width:100%; padding:14px; font-size:16px; border-radius:10px; border:0;
           cursor:pointer; margin-top:10px; color:#fff; }
  .btn-qwen { background:#3a6ea5; } .btn-comfy { background:#a55e3a; }
  button:disabled { opacity:.45; cursor:not-allowed; }
  #log { font-size:13px; color:#9aa0a6; min-height:18px; margin-top:12px; }
  .bar { height:6px; background:#2d313a; border-radius:3px; overflow:hidden; margin:10px 0 2px; }
  .bar>div { height:100%; background:#5dd46f; }
</style></head><body>
<h1>GPU 切换 · Qwen4 无审查版 / ComfyUI H3</h1>
<div class="card">
  <div class="status"><span>当前模式</span><b class="mode" id="mode">-</b></div>
  <div class="bar"><div id="gpubar" style="width:0%"></div></div>
  <div class="status"><span>显存占用</span><span id="gpu" class="muted">-</span></div>
  <div class="status"><span>Ollama 服务</span><span id="ollama">-</span></div>
  <div class="status"><span>Qwen4 无审查版 驻留</span><span id="qwen">-</span></div>
  <div class="status"><span>ComfyUI (8188)</span><span id="comfy">-</span></div>
</div>
<div class="card">
  <button class="btn-qwen" id="bq" onclick="sw('qwen')">切换到 Qwen 模式（本地模型）</button>
  <button class="btn-comfy" id="bc" onclick="sw('comfyui')">切换到 ComfyUI 模式（视频生成）</button>
  <div id="log"></div>
</div>
<script>
let busy = false;
function set(el, ok, txt) {
  const e = document.getElementById(el);
  e.className = ok ? 'ok' : 'bad'; e.textContent = txt;
}
async function refresh() {
  try {
    const s = await (await fetch('/api/status')).json();
    const names = {qwen:'Qwen4 无审查版', comfyui:'ComfyUI 视频生成',
                   ollama_idle:'Ollama 空闲（模型未加载）', idle:'空闲（无服务）'};
    document.getElementById('mode').textContent = names[s.mode] || s.mode;
    const g = s.gpu_used;
    document.getElementById('gpu').textContent = g == null ? '未知' : g + ' / ' + s.gpu_total + ' MiB';
    document.getElementById('gpubar').style.width = (g / s.gpu_total * 100) + '%';
    set('ollama', s.ollama, s.ollama ? '运行中' : '已停止');
    set('qwen', s.qwen_loaded, s.qwen_loaded ? '已驻留显存' : '未加载');
    set('comfy', s.comfyui, s.comfyui ? '运行中' : '已停止');
    document.getElementById('log').textContent =
      s.stale ? '⚠️ 探测暂时无响应, 显示上次成功状态' : '';
  } catch (e) { document.getElementById('log').textContent = '状态获取失败: ' + e; }
}
async function sw(target) {
  if (busy) return; busy = true;
  document.getElementById('bq').disabled = true;
  document.getElementById('bc').disabled = true;
  document.getElementById('log').textContent = '切换中，约需 30-60 秒，请勿关闭页面...';
  try {
    const r = await fetch('/api/switch/' + target, {method: 'POST'});
    const j = await r.json();
    document.getElementById('log').textContent = j.ok ? '✅ 切换完成' : ('❌ 失败: ' + j.error);
  } catch (e) { document.getElementById('log').textContent = '❌ 请求异常: ' + e; }
  busy = false;
  document.getElementById('bq').disabled = false;
  document.getElementById('bc').disabled = false;
  refresh();
}
refresh(); setInterval(refresh, 3000);
</script></body></html>'''

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        data = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            self._send(200, PAGE, 'text/html; charset=utf-8')
        elif self.path == '/api/status':
            self._send(200, status_json())
        else:
            self._send(404, '{"error":"not found"}')

    def do_POST(self):
        if not self.path.startswith('/api/switch/'):
            self._send(404, '{"error":"not found"}')
            return
        target = self.path.rsplit('/', 1)[1]
        if not _switch_lock.acquire(blocking=False):
            self._send(409, '{"ok":false,"error":"已有切换在进行中"}')
            return
        try:
            if target == 'qwen':
                switch_to_qwen()
            elif target == 'comfyui':
                switch_to_comfyui()
            else:
                self._send(400, '{"ok":false,"error":"unknown target"}')
                return
            self._send(200, json.dumps({'ok': True, 'status': get_status()},
                                       ensure_ascii=False))
        except Exception as e:
            self._send(500, json.dumps({'ok': False, 'error': str(e)},
                                       ensure_ascii=False))
        finally:
            _switch_lock.release()

    def log_message(self, *a):
        pass

class Server(ThreadingHTTPServer):
    # Windows 下默认 SO_REUSEADDR 会导致同端口被重复绑定 (实测出双实例), 必须关掉
    allow_reuse_address = False

if __name__ == '__main__':
    threading.Thread(target=_poll_loop, daemon=True).start()
    srv = Server(('127.0.0.1', PORT), Handler)
    print(f'GPU switch console on http://127.0.0.1:{PORT}')
    srv.serve_forever()
