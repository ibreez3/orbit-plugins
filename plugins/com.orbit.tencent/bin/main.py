import datetime
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request

config = {}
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

def load_credentials():
    if (config.get("authMode") or "secret_key") == "cli_profile":
        path = os.path.expanduser("~/.tccli/default.credential")
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("secretId") and data.get("secretKey"):
                return data["secretId"], data["secretKey"]
        raise RuntimeError("未在 ~/.tccli/default.credential 找到有效凭据，请先配置 tccli 或切换到 Orbit Vault")
    sid = (call_host("host.secrets.get", {"key": "secretId"}) or {}).get("value") or ""
    skey = (call_host("host.secrets.get", {"key": "secretKey"}) or {}).get("value") or ""
    if not sid or not skey:
        raise RuntimeError("尚未配置腾讯云 SecretId / SecretKey，请在「设置 → 插件 → 腾讯云 CVM」中填写")
    return sid.strip(), skey.strip()

def sign_tc3(secret_id, secret_key, service, host, action, version, region, payload_obj):
    timestamp = int(time.time())
    date = datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc).strftime("%Y-%m-%d")
    payload = json.dumps(payload_obj, separators=(",", ":"))
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_headers = f"content-type:application/json; charset=utf-8\nhost:{host}\n"
    signed_headers = "content-type;host"
    canonical_req = f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    scope = f"{date}/{service}/tc3_request"
    string_to_sign = f"TC3-HMAC-SHA256\n{timestamp}\n{scope}\n{hashlib.sha256(canonical_req.encode('utf-8')).hexdigest()}"

    def h(key, msg):
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    secret_date = h(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = h(secret_date, service)
    secret_signing = h(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth = f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, SignedHeaders={signed_headers}, Signature={signature}"

    req = urllib.request.Request(
        f"https://{host}",
        data=payload.encode("utf-8"),
        method="POST",
        headers={
            "Authorization": auth,
            "Content-Type": "application/json; charset=utf-8",
            "Host": host,
            "X-TC-Action": action,
            "X-TC-Timestamp": str(timestamp),
            "X-TC-Version": version,
            "X-TC-Region": region,
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8")).get("Response", {})
    if "Error" in data:
        raise RuntimeError(f"{data['Error'].get('Code')}: {data['Error'].get('Message')}")
    return data

def get_regions():
    raw = str(config.get("regions") or "ap-guangzhou")
    return [r.strip() for r in raw.split(",") if r.strip()]

def fetch_all_instances():
    sid, skey = load_credentials()
    items = []
    for region in get_regions():
        resp = sign_tc3(sid, skey, "cvm", "cvm.tencentcloudapi.com", "DescribeInstances", "2017-03-12", region, {"Limit": 100})
        for inst in resp.get("InstanceSet", []):
            inst["_region"] = region
            items.append(inst)
    return items

def render_panel():
    try:
        instances = fetch_all_instances()
    except Exception as e:
        return {
            "title": "腾讯云 CVM 与安全组",
            "refreshAction": "refresh",
            "blocks": [{"type": "empty_state", "title": "腾讯云插件待配置", "message": str(e)}]
        }

    running = sum(1 for i in instances if i.get("InstanceState") == "RUNNING")
    rows = []
    for inst in instances:
        pub = (inst.get("PublicIpAddresses") or [None])[0]
        priv = (inst.get("PrivateIpAddresses") or [None])[0]
        iid = inst.get("InstanceId", "")
        name = inst.get("InstanceName") or iid
        region = inst.get("_region", "")
        rows.append({
            "id": iid,
            "cells": {
                "name": name,
                "ip": pub or priv or "-",
                "spec": inst.get("InstanceType", "-"),
                "status": inst.get("InstanceState", "-"),
                "region": region
            },
            "rowActions": [{
                "id": "reboot",
                "label": "重启",
                "style": "danger",
                "payload": {"region": region, "instanceId": iid, "name": name},
                "confirm": {"title": f"确认重启腾讯云 CVM {name}？", "message": "实例将执行重启，当前 SSH 连接会中断。"}
            }]
        })

    return {
        "title": "腾讯云 CVM 与安全组",
        "refreshAction": "refresh",
        "blocks": [
            {
                "type": "stats_row",
                "items": [
                    {"label": "CVM 总数", "value": str(len(instances)), "tone": "default"},
                    {"label": "运行中", "value": str(running), "tone": "success"},
                    {"label": "同步地域", "value": str(len(get_regions())), "tone": "default"}
                ]
            },
            {
                "type": "table",
                "title": "CVM 实例列表",
                "searchable": True,
                "columns": [
                    {"key": "name", "title": "实例名"},
                    {"key": "ip", "title": "IP"},
                    {"key": "spec", "title": "规格"},
                    {"key": "status", "title": "状态"},
                    {"key": "region", "title": "地域"}
                ],
                "rows": rows
            }
        ]
    }

def handle(method, params):
    global config
    if method == "initialize":
        config = (params or {}).get("config") or {}
        return {"ok": True}
    if method == "inventory.sync":
        instances = fetch_all_instances()
        folders = {}
        servers = []
        default_user = str(config.get("defaultUsername") or "root")
        for inst in instances:
            region = inst.get("_region", "default")
            folders[region] = {"externalId": region, "name": f"腾讯云 · {region}", "parentId": None}
            pub = (inst.get("PublicIpAddresses") or [None])[0]
            priv = (inst.get("PrivateIpAddresses") or [None])[0]
            host = pub or priv
            if not host:
                continue
            servers.append({
                "externalId": inst.get("InstanceId"),
                "name": inst.get("InstanceName") or inst.get("InstanceId"),
                "host": host,
                "port": 22,
                "username": default_user,
                "folderId": region,
                "tags": ["tencent", region, str(inst.get("InstanceState", "unknown")).lower()],
                "metadata": {"provider": "tencent", "instanceId": inst.get("InstanceId"), "region": region}
            })
        return {"folders": list(folders.values()), "servers": servers}
    if method == "panel.render":
        return render_panel()
    if method == "panel.action":
        action_id = (params or {}).get("actionId")
        payload = (params or {}).get("payload") or {}
        if action_id == "reboot":
            sid, skey = load_credentials()
            sign_tc3(sid, skey, "cvm", "cvm.tencentcloudapi.com", "RebootInstances", "2017-03-12", payload.get("region"), {
                "InstanceIds": [payload.get("instanceId")]
            })
            return {"toast": {"level": "success", "message": f"已提交重启指令：{payload.get('name')}"}, "panel": render_panel()}
        return {"panel": render_panel()}
    if method == "ai.invokeTool":
        instances = fetch_all_instances()
        return {"count": len(instances)}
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
    except Exception as e:
        if req_id is not None:
            send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(e)}})
