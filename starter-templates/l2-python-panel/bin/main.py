import json
import sys

cb_seq = 0

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

def call_host(method, params):
    global cb_seq
    cb_seq += 1
    req_id = f"cb-{cb_seq}"
    send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
    while True:
        line = sys.stdin.readline()
        if not line:
            raise RuntimeError("host closed stdin")
        msg = json.loads(line)
        if msg.get("id") == req_id:
            if "error" in msg:
                raise RuntimeError(msg["error"].get("message", "host error"))
            return msg.get("result")

def handle(method, params):
    if method == "initialize":
        return {"ok": True}
    if method in ("panel.render", "panel.action"):
        ctx = (params or {}).get("sessionContext") or {}
        server_id = ctx.get("serverId") or ""
        if not server_id:
            return {
                "title": "Hello 插件示例",
                "blocks": [{
                    "type": "empty_state",
                    "title": "请先连接一台 SSH 服务器",
                    "message": "连接后点击刷新即可读取远端主机信息。"
                }]
            }
        res = call_host("host.ssh.exec", {"serverId": server_id, "command": "uname -a && uptime", "timeoutMs": 5000})
        doc = {
            "title": f"Hello · {ctx.get('serverName') or 'SSH'}",
            "blocks": [{
                "type": "code_block",
                "title": "远端主机信息",
                "language": "text",
                "code": (res.get("stdout") or res.get("stderr") or "").strip()
            }]
        }
        return {"panel": doc} if method == "panel.action" else doc
    return {"ok": True}

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    if msg.get("method") == "shutdown":
        break
    req_id = msg.get("id")
    try:
        res = handle(msg.get("method"), msg.get("params"))
        if req_id is not None:
            send({"jsonrpc": "2.0", "id": req_id, "result": res})
    except Exception as exc:
        if req_id is not None:
            send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}})
