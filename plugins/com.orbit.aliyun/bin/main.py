import base64
import datetime
import hashlib
import hmac
import json
import os
import sys
import urllib.parse
import urllib.request
import uuid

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
    mode = config.get("authMode") or "access_key"
    if mode == "cli_profile":
        cfg_path = os.path.expanduser("~/.aliyun/config.json")
        if os.path.isfile(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            current = data.get("current")
            for p in data.get("profiles", []):
                if p.get("name") == current and p.get("access_key_id") and p.get("access_key_secret"):
                    return p["access_key_id"], p["access_key_secret"]
        raise RuntimeError("未在 ~/.aliyun/config.json 找到有效的默认 Profile，请先运行 aliyun configure 或切换到 Vault AccessKey")
    ak = (call_host("host.secrets.get", {"key": "accessKeyId"}) or {}).get("value") or ""
    sk = (call_host("host.secrets.get", {"key": "accessKeySecret"}) or {}).get("value") or ""
    if not ak or not sk:
        raise RuntimeError("尚未配置阿里云 AccessKey ID / Secret，请在「设置 → 插件 → 阿里云 ECS」中填写")
    return ak.strip(), sk.strip()

def pct_encode(s):
    return urllib.parse.quote(str(s), safe="~")

def aliyun_rpc(ak, sk, region, action, extra_params=None):
    params = {
        "Format": "JSON",
        "Version": "2014-05-26",
        "AccessKeyId": ak,
        "SignatureMethod": "HMAC-SHA1",
        "Timestamp": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "SignatureVersion": "1.0",
        "SignatureNonce": str(uuid.uuid4()),
        "Action": action,
        "RegionId": region,
    }
    if extra_params:
        params.update(extra_params)
    canonical = "&".join(f"{pct_encode(k)}={pct_encode(params[k])}" for k in sorted(params.keys()))
    string_to_sign = f"GET&%2F&{pct_encode(canonical)}"
    digest = hmac.new((sk + "&").encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha1).digest()
    params["Signature"] = base64.b64encode(digest).decode("utf-8")
    query = urllib.parse.urlencode(params)
    url = f"https://ecs.{region}.aliyuncs.com/?{query}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8"))

def get_regions():
    raw = str(config.get("regions") or "cn-hangzhou")
    return [r.strip() for r in raw.split(",") if r.strip()]

def fetch_all_instances():
    ak, sk = load_credentials()
    instances = []
    for region in get_regions():
        data = aliyun_rpc(ak, sk, region, "DescribeInstances", {"PageSize": "100"})
        for inst in (data.get("Instances") or {}).get("Instance", []):
            inst["_region"] = region
            instances.append(inst)
    return instances

def pick_ip(inst):
    pub_list = (inst.get("PublicIpAddress") or {}).get("IpAddress") or []
    eip = (inst.get("EipAddress") or {}).get("IpAddress") or ""
    priv_list = ((inst.get("VpcAttributes") or {}).get("PrivateIpAddress") or {}).get("IpAddress") or []
    public_ip = eip or (pub_list[0] if pub_list else "")
    private_ip = priv_list[0] if priv_list else ""
    if config.get("ipPreference") == "private_only":
        return private_ip or public_ip, public_ip, private_ip
    return public_ip or private_ip, public_ip, private_ip

def detect_my_public_ip():
    with urllib.request.urlopen("https://api.ipify.org", timeout=6) as resp:
        return resp.read().decode("utf-8").strip()

def render_panel(extra_notice=None):
    try:
        instances = fetch_all_instances()
    except Exception as e:
        return {
            "title": "阿里云 ECS 与安全组",
            "refreshAction": "refresh",
            "blocks": [{
                "type": "empty_state",
                "title": "阿里云插件待配置",
                "message": str(e)
            }]
        }

    running = sum(1 for i in instances if i.get("Status") == "Running")
    rows = []
    for inst in instances:
        host_ip, pub_ip, priv_ip = pick_ip(inst)
        sgs = (inst.get("SecurityGroupIds") or {}).get("SecurityGroupId") or []
        sg_id = sgs[0] if sgs else ""
        iid = inst.get("InstanceId", "")
        region = inst.get("_region", "")
        name = inst.get("InstanceName") or iid
        row_actions = []
        if sg_id:
            row_actions.append({
                "id": "allow_my_ip",
                "label": "放行本机IP",
                "style": "primary",
                "payload": {"region": region, "securityGroupId": sg_id, "name": name},
                "confirm": {"title": f"放行本机公网 IP 到 {sg_id}？", "message": "将自动查询本机出口公网 IP 并放行 TCP 22 端口。"}
            })
        row_actions.append({
            "id": "reboot",
            "label": "重启",
            "style": "danger",
            "payload": {"region": region, "instanceId": iid, "name": name},
            "confirm": {"title": f"确认重启实例 {name} ({iid})？", "message": "实例将执行软重启，现有 SSH 连接会断开。"}
        })
        rows.append({
            "id": iid,
            "cells": {
                "name": name,
                "ip": pub_ip or priv_ip or "-",
                "spec": inst.get("InstanceType", "-"),
                "status": inst.get("Status", "-"),
                "region": region
            },
            "rowActions": row_actions
        })

    blocks = [
        {
            "type": "stats_row",
            "items": [
                {"label": "ECS 总数", "value": str(len(instances)), "tone": "default"},
                {"label": "运行中", "value": str(running), "tone": "success"},
                {"label": "同步地域", "value": str(len(get_regions())), "tone": "default"}
            ]
        },
        {
            "type": "action_bar",
            "actions": [
                {"id": "sync_hint", "label": "刷新实例列表", "style": "primary"}
            ]
        },
        {
            "type": "table",
            "title": "ECS 实例列表",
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
    if extra_notice:
        blocks.insert(0, {"type": "markdown", "content": extra_notice})
    return {"title": "阿里云 ECS 与安全组", "refreshAction": "refresh", "blocks": blocks}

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
            folders[region] = {"externalId": region, "name": f"阿里云 · {region}", "parentId": None}
            host_ip, pub_ip, priv_ip = pick_ip(inst)
            if not host_ip:
                continue
            servers.append({
                "externalId": inst.get("InstanceId"),
                "name": inst.get("InstanceName") or inst.get("InstanceId"),
                "host": host_ip,
                "port": 22,
                "username": default_user,
                "folderId": region,
                "tags": ["aliyun", region, inst.get("Status", "unknown").lower()],
                "metadata": {
                    "provider": "aliyun",
                    "instanceId": inst.get("InstanceId"),
                    "regionId": region,
                    "publicIp": pub_ip,
                    "privateIp": priv_ip,
                    "instanceType": inst.get("InstanceType")
                }
            })
        return {"folders": list(folders.values()), "servers": servers}
    if method == "panel.render":
        return render_panel()
    if method == "panel.action":
        action_id = (params or {}).get("actionId")
        payload = (params or {}).get("payload") or {}
        if action_id == "allow_my_ip":
            ak, sk = load_credentials()
            my_ip = detect_my_public_ip()
            region = payload.get("region")
            sg_id = payload.get("securityGroupId")
            aliyun_rpc(ak, sk, region, "AuthorizeSecurityGroup", {
                "SecurityGroupId": sg_id,
                "IpProtocol": "tcp",
                "PortRange": "22/22",
                "SourceCidrIp": f"{my_ip}/32",
                "Policy": "accept",
                "Description": "Orbit 临时放行 SSH"
            })
            return {
                "toast": {"level": "success", "message": f"已向安全组 {sg_id} 放行 {my_ip}/32 (TCP 22)"},
                "panel": render_panel(f"> 已成功放行本机公网 IP `{my_ip}/32` 到安全组 `{sg_id}`。")
            }
        if action_id == "reboot":
            ak, sk = load_credentials()
            aliyun_rpc(ak, sk, payload.get("region"), "RebootInstance", {"InstanceId": payload.get("instanceId")})
            return {
                "toast": {"level": "success", "message": f"已提交重启指令：{payload.get('name')}"},
                "panel": render_panel()
            }
        return {"panel": render_panel()}
    if method == "ai.invokeTool":
        instances = fetch_all_instances()
        return {"count": len(instances), "instances": [
            {"id": i.get("InstanceId"), "name": i.get("InstanceName"), "status": i.get("Status"), "type": i.get("InstanceType"), "region": i.get("_region")}
            for i in instances[:30]
        ]}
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
