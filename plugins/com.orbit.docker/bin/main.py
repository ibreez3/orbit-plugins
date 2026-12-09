import json
import shlex
import sys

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

def storage_get(key, default=None):
    try:
        res = call_host("host.storage.get", {"key": key})
        val = (res or {}).get("value")
        return default if val is None else val
    except Exception:
        return default

def storage_set(key, value):
    try:
        call_host("host.storage.set", {"key": key, "value": value})
    except Exception:
        pass

def docker_bin():
    prefix = str(config.get("dockerPrefix") or "").strip()
    return f"{prefix} docker" if prefix else "docker"

def ssh_exec(server_id, command, timeout_ms=20000):
    return call_host("host.ssh.exec", {"serverId": server_id, "command": command, "timeoutMs": timeout_ms})

def nav_bar(active_tab):
    tabs = [
        ("containers", "容器"),
        ("images", "镜像"),
        ("compose", "编排"),
        ("storage_net", "卷与网络"),
        ("system", "系统与清理"),
    ]
    return {
        "type": "action_bar",
        "actions": [
            {
                "id": "switch_tab",
                "label": label,
                "style": "primary" if tab_id == active_tab else "secondary",
                "payload": {"tab": tab_id}
            }
            for tab_id, label in tabs
        ]
    }

def empty_no_server():
    return {
        "title": "Docker 管理",
        "blocks": [{
            "type": "empty_state",
            "title": "请先连接一台已保存的 SSH 服务器",
            "message": "连接 Linux 服务器后，点击刷新即可管理容器、镜像、Compose 编排、数据卷、网络与磁盘清理。"
        }]
    }

def render_error_panel(server_name, active_tab, title, message):
    return {
        "title": f"Docker · {server_name}",
        "refreshAction": "refresh",
        "blocks": [
            nav_bar(active_tab),
            {
                "type": "empty_state",
                "title": title,
                "message": message or "请确认远端已安装 Docker 且当前用户具备访问权限（或可在插件配置中设置 sudo 前缀）。"
            }
        ]
    }

def render_containers(server_id, server_name, extra_blocks=None):
    cfilter = str(storage_get("containerFilter", "all" if config.get("showStopped", True) else "running") or "all")
    if cfilter not in ("all", "running", "stopped"):
        cfilter = "all"
    fmt = "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}"
    res = ssh_exec(server_id, f"{docker_bin()} ps -a --format '{fmt}' 2>&1")
    stdout = (res.get("stdout") or "").strip()
    stderr = (res.get("stderr") or "").strip()
    if res.get("exitCode", 0) != 0:
        return render_error_panel(server_name, "containers", "无法获取 Docker 容器列表", stderr or stdout)

    all_rows = []
    running = 0
    stopped = 0
    abnormal = 0
    for line in [l for l in stdout.splitlines() if l.strip()]:
        parts = line.split("\t")
        while len(parts) < 5:
            parts.append("")
        cid, name, image, status, ports = parts[:5]
        low = status.lower()
        is_up = low.startswith("up")
        if is_up:
            running += 1
        else:
            stopped += 1
            if low.startswith("exited") and "(0)" not in low:
                abnormal += 1

        if cfilter == "running" and not is_up:
            continue
        if cfilter == "stopped" and is_up:
            continue

        if is_up:
            row_actions = [
                {"id": "exec_shell", "label": "终端", "style": "primary", "payload": {"containerId": cid, "name": name}},
                {"id": "logs", "label": "日志", "style": "secondary", "payload": {"containerId": cid, "name": name}},
                {"id": "follow_logs", "label": "实时日志流", "style": "secondary", "payload": {"containerId": cid, "name": name}},
                {"id": "inspect_container", "label": "详情", "style": "secondary", "payload": {"containerId": cid, "name": name}},
                {
                    "id": "restart",
                    "label": "重启",
                    "style": "secondary",
                    "payload": {"containerId": cid, "name": name},
                    "confirm": {"title": f"确认重启容器 {name}？", "message": f"将在 {server_name} 上执行 docker restart {name}"}
                },
                {
                    "id": "stop",
                    "label": "停止",
                    "style": "danger",
                    "payload": {"containerId": cid, "name": name},
                    "confirm": {"title": f"确认停止容器 {name}？", "message": f"将在 {server_name} 上执行 docker stop {name}"}
                }
            ]
        else:
            row_actions = [
                {"id": "start", "label": "启动", "style": "primary", "payload": {"containerId": cid, "name": name}},
                {"id": "logs", "label": "日志", "style": "secondary", "payload": {"containerId": cid, "name": name}},
                {"id": "inspect_container", "label": "详情", "style": "secondary", "payload": {"containerId": cid, "name": name}},
                {
                    "id": "restart",
                    "label": "重启",
                    "style": "secondary",
                    "payload": {"containerId": cid, "name": name},
                    "confirm": {"title": f"确认重启容器 {name}？", "message": f"将在 {server_name} 上执行 docker restart {name}"}
                },
                {
                    "id": "remove_container",
                    "label": "删除",
                    "style": "danger",
                    "payload": {"containerId": cid, "name": name},
                    "confirm": {"title": f"确认删除容器 {name}？", "message": f"将执行 docker rm {name}，该操作不可撤销。"}
                }
            ]

        all_rows.append({
            "id": cid,
            "cells": {
                "name": name,
                "image": image,
                "status": status,
                "ports": ports or "-"
            },
            "rowActions": row_actions
        })

    blocks = [
        nav_bar("containers"),
        {
            "type": "stats_row",
            "items": [
                {"label": "总容器", "value": str(running + stopped), "tone": "default"},
                {"label": "运行中", "value": str(running), "tone": "success"},
                {"label": "已停止", "value": str(stopped), "tone": "warning" if stopped else "default"},
                {"label": "异常退出", "value": str(abnormal), "tone": "danger" if abnormal else "default"}
            ]
        },
        {
            "type": "action_bar",
            "actions": [
                {"id": "set_filter", "label": f"全部 ({running + stopped})", "style": "primary" if cfilter == "all" else "secondary", "payload": {"filter": "all"}},
                {"id": "set_filter", "label": f"运行中 ({running})", "style": "primary" if cfilter == "running" else "secondary", "payload": {"filter": "running"}},
                {"id": "set_filter", "label": f"已停止 ({stopped})", "style": "primary" if cfilter == "stopped" else "secondary", "payload": {"filter": "stopped"}},
                {"id": "container_stats", "label": "资源统计", "style": "secondary"},
                {
                    "id": "prune_containers",
                    "label": "清理已停止",
                    "style": "danger",
                    "confirm": {"title": "确认清理所有已停止容器？", "message": f"将在 {server_name} 上执行 docker container prune -f。"}
                }
            ]
        },
        {
            "type": "table",
            "title": "容器列表",
            "searchable": True,
            "columns": [
                {"key": "name", "title": "容器名"},
                {"key": "image", "title": "镜像"},
                {"key": "status", "title": "状态"},
                {"key": "ports", "title": "端口"}
            ],
            "bulkActions": [
                {"id": "batch_start", "label": "批量启动", "style": "primary"},
                {
                    "id": "batch_restart",
                    "label": "批量重启",
                    "style": "secondary",
                    "confirm": {"title": "确认批量重启选中的 {{count}} 个容器？", "message": f"将在 {server_name} 上依次重启所选容器。"}
                },
                {
                    "id": "batch_stop",
                    "label": "批量停止",
                    "style": "danger",
                    "confirm": {"title": "确认批量停止选中的 {{count}} 个容器？", "message": f"将在 {server_name} 上停止所选容器。"}
                },
                {
                    "id": "batch_remove_containers",
                    "label": "批量删除",
                    "style": "danger",
                    "confirm": {"title": "确认批量删除选中的 {{count}} 个容器？", "message": f"将在 {server_name} 上执行 docker rm -f，运行中的容器也会被强制停止并删除。"}
                }
            ],
            "rows": all_rows
        }
    ]
    if extra_blocks:
        blocks.extend(extra_blocks)
    return {"title": f"Docker · {server_name}", "subtitle": "容器管理", "refreshAction": "refresh", "blocks": blocks}

def render_images(server_id, server_name, extra_blocks=None):
    fmt = "{{.ID}}\t{{.Repository}}:{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}"
    res = ssh_exec(server_id, f"{docker_bin()} images --format '{fmt}' 2>&1")
    stdout = (res.get("stdout") or "").strip()
    stderr = (res.get("stderr") or "").strip()
    if res.get("exitCode", 0) != 0:
        return render_error_panel(server_name, "images", "无法获取镜像列表", stderr or stdout)

    rows = []
    dangling = 0
    seen = set()
    for line in [l for l in stdout.splitlines() if l.strip()]:
        parts = line.split("\t")
        while len(parts) < 4:
            parts.append("")
        img_id, repo_tag, size, created = parts[:4]
        if "<none>" in repo_tag:
            dangling += 1
        target_ref = img_id if "<none>" in repo_tag else repo_tag
        row_id = target_ref
        if row_id in seen:
            continue
        seen.add(row_id)
        rows.append({
            "id": row_id,
            "cells": {
                "repo": repo_tag,
                "id": img_id[:12],
                "size": size,
                "created": created
            },
            "rowActions": [
                {"id": "image_history", "label": "层历史", "style": "secondary", "payload": {"imageRef": target_ref, "label": repo_tag}},
                {"id": "image_run_cmd", "label": "运行模板", "style": "secondary", "payload": {"imageRef": target_ref}},
                {
                    "id": "remove_image",
                    "label": "删除",
                    "style": "danger",
                    "payload": {"imageRef": target_ref, "label": repo_tag},
                    "confirm": {"title": f"确认删除镜像 {repo_tag}？", "message": f"将执行 docker rmi {target_ref}。若被容器引用会删除失败。"}
                }
            ]
        })

    blocks = [
        nav_bar("images"),
        {
            "type": "stats_row",
            "items": [
                {"label": "本地镜像", "value": str(len(rows)), "tone": "default"},
                {"label": "悬空镜像", "value": str(dangling), "tone": "warning" if dangling else "default"}
            ]
        },
        {
            "type": "action_bar",
            "actions": [
                {
                    "id": "prune_images",
                    "label": "清理悬空镜像",
                    "style": "secondary",
                    "confirm": {"title": "确认清理悬空镜像？", "message": f"将在 {server_name} 上执行 docker image prune -f。"}
                },
                {
                    "id": "prune_unused_images",
                    "label": "清理所有未使用镜像",
                    "style": "danger",
                    "confirm": {"title": "确认清理所有未被容器使用的镜像？", "message": f"将在 {server_name} 上执行 docker image prune -a -f，释放所有闲置镜像空间。"}
                }
            ]
        },
        {
            "type": "form",
            "title": "拉取镜像 (docker pull)",
            "fields": [
                {"key": "image", "label": "镜像地址", "type": "string", "placeholder": "例如 nginx:alpine 或 harbor.example.com/repo:tag"}
            ],
            "submitAction": "pull_image",
            "submitLabel": "在终端拉取镜像"
        },
        {
            "type": "table",
            "title": "本地镜像列表",
            "searchable": True,
            "columns": [
                {"key": "repo", "title": "仓库:标签"},
                {"key": "id", "title": "镜像 ID"},
                {"key": "size", "title": "大小"},
                {"key": "created", "title": "创建时间"}
            ],
            "bulkActions": [
                {
                    "id": "batch_remove_images",
                    "label": "批量删除",
                    "style": "danger",
                    "confirm": {"title": "确认批量删除选中的 {{count}} 个镜像？", "message": f"将在 {server_name} 上执行 docker rmi。"}
                },
                {
                    "id": "batch_force_remove_images",
                    "label": "强制删除 (-f)",
                    "style": "danger",
                    "confirm": {"title": "确认强制删除选中的 {{count}} 个镜像？", "message": f"将在 {server_name} 上执行 docker rmi -f。"}
                }
            ],
            "rows": rows
        }
    ]
    if extra_blocks:
        blocks.extend(extra_blocks)
    return {"title": f"Docker · {server_name}", "subtitle": "镜像管理", "refreshAction": "refresh", "blocks": blocks}

def render_compose(server_id, server_name, extra_blocks=None):
    dbin = docker_bin()
    cmd = (
        f"({dbin} compose ls -a --format json 2>/dev/null || true); "
        f"echo '__ORBIT_SPLIT__'; "
        f"{dbin} ps -a --filter label=com.docker.compose.project "
        f"--format '{{{{.Label \"com.docker.compose.project\"}}}}\t{{{{.Status}}}}\t"
        f"{{{{.Label \"com.docker.compose.project.working_dir\"}}}}\t"
        f"{{{{.Label \"com.docker.compose.project.config_files\"}}}}' 2>&1"
    )
    res = ssh_exec(server_id, cmd)
    raw = res.get("stdout") or ""
    parts = raw.split("__ORBIT_SPLIT__", 1)
    v2_raw = parts[0].strip()
    label_raw = parts[1].strip() if len(parts) > 1 else ""

    projects = []
    parsed_v2 = False
    if v2_raw:
        try:
            data = json.loads(v2_raw)
            if isinstance(data, dict):
                data = [data]
            if isinstance(data, list) and data:
                for item in data:
                    name = str(item.get("Name") or "")
                    if not name:
                        continue
                    projects.append({
                        "name": name,
                        "status": str(item.get("Status") or "-"),
                        "configFiles": str(item.get("ConfigFiles") or "-")
                    })
                parsed_v2 = True
        except Exception:
            pass

    if not parsed_v2 and label_raw:
        agg = {}
        for line in [l for l in label_raw.splitlines() if l.strip()]:
            cols = line.split("\t")
            while len(cols) < 4:
                cols.append("")
            pname, st, wdir, cfiles = cols[:4]
            if not pname:
                continue
            entry = agg.setdefault(pname, {"up": 0, "total": 0, "config": cfiles or wdir or "-"})
            entry["total"] += 1
            if st.lower().startswith("up"):
                entry["up"] += 1
            if not entry["config"] or entry["config"] == "-":
                entry["config"] = cfiles or wdir or "-"
        for pname, info in sorted(agg.items()):
            projects.append({
                "name": pname,
                "status": f"running({info['up']}/{info['total']})" if info["up"] else f"exited({info['total']})",
                "configFiles": info["config"]
            })

    running_count = sum(1 for p in projects if "running" in p["status"].lower() or "up" in p["status"].lower())
    storage_set("composeConfigs", {p["name"]: p["configFiles"] for p in projects})
    rows = []
    for p in projects:
        pname = p["name"]
        cfiles = p["configFiles"]
        rows.append({
            "id": pname,
            "cells": {
                "name": pname,
                "status": p["status"],
                "config": cfiles
            },
            "rowActions": [
                {"id": "compose_up", "label": "启动", "style": "primary", "payload": {"project": pname, "configFiles": cfiles}},
                {"id": "compose_logs", "label": "日志流", "style": "secondary", "payload": {"project": pname, "configFiles": cfiles}},
                {
                    "id": "compose_restart",
                    "label": "重启",
                    "style": "secondary",
                    "payload": {"project": pname, "configFiles": cfiles},
                    "confirm": {"title": f"确认重启编排项目 {pname}？", "message": "将重启该项目下的所有容器。"}
                },
                {
                    "id": "compose_stop",
                    "label": "停止",
                    "style": "danger",
                    "payload": {"project": pname, "configFiles": cfiles},
                    "confirm": {"title": f"确认停止编排项目 {pname}？", "message": "将停止该项目下的所有容器。"}
                }
            ]
        })

    blocks = [
        nav_bar("compose"),
        {
            "type": "stats_row",
            "items": [
                {"label": "编排项目", "value": str(len(rows)), "tone": "default"},
                {"label": "运行中", "value": str(running_count), "tone": "success" if running_count else "default"}
            ]
        }
    ]
    if rows:
        blocks.append({
            "type": "table",
            "title": "Compose 编排项目",
            "searchable": True,
            "columns": [
                {"key": "name", "title": "项目名"},
                {"key": "status", "title": "状态"},
                {"key": "config", "title": "配置文件 / 目录"}
            ],
            "bulkActions": [
                {"id": "batch_compose_up", "label": "批量启动", "style": "primary"},
                {
                    "id": "batch_compose_restart",
                    "label": "批量重启",
                    "style": "secondary",
                    "confirm": {"title": "确认批量重启选中的 {{count}} 个编排项目？", "message": "将重启所选项目下的全部容器。"}
                },
                {
                    "id": "batch_compose_stop",
                    "label": "批量停止",
                    "style": "danger",
                    "confirm": {"title": "确认批量停止选中的 {{count}} 个编排项目？", "message": "将停止所选项目下的全部容器。"}
                }
            ],
            "rows": rows
        })
    else:
        blocks.append({
            "type": "empty_state",
            "title": "未发现 Compose 编排项目",
            "message": "当前主机没有通过 docker compose / docker-compose 启动的项目。"
        })
    if extra_blocks:
        blocks.extend(extra_blocks)
    return {"title": f"Docker · {server_name}", "subtitle": "Compose 编排", "refreshAction": "refresh", "blocks": blocks}

def render_storage_net(server_id, server_name, extra_blocks=None):
    dbin = docker_bin()
    cmd = (
        f"{dbin} volume ls --format '{{{{.Name}}}}\t{{{{.Driver}}}}\t{{{{.Scope}}}}' 2>&1; "
        f"echo '__ORBIT_SPLIT__'; "
        f"{dbin} network ls --format '{{{{.ID}}}}\t{{{{.Name}}}}\t{{{{.Driver}}}}\t{{{{.Scope}}}}' 2>&1"
    )
    res = ssh_exec(server_id, cmd)
    raw = res.get("stdout") or ""
    if res.get("exitCode", 0) != 0 and "__ORBIT_SPLIT__" not in raw:
        return render_error_panel(server_name, "storage_net", "无法读取数据卷与网络", res.get("stderr") or raw)

    parts = raw.split("__ORBIT_SPLIT__", 1)
    vol_lines = [l for l in parts[0].strip().splitlines() if l.strip()]
    net_lines = [l for l in (parts[1].strip().splitlines() if len(parts) > 1 else []) if l.strip()]

    vol_rows = []
    for line in vol_lines:
        cols = line.split("\t")
        while len(cols) < 3:
            cols.append("")
        vname, vdriver, vscope = cols[:3]
        vol_rows.append({
            "id": vname,
            "cells": {"name": vname, "driver": vdriver, "scope": vscope or "local"},
            "rowActions": [
                {"id": "inspect_volume", "label": "详情", "style": "secondary", "payload": {"name": vname}},
                {
                    "id": "remove_volume",
                    "label": "删除",
                    "style": "danger",
                    "payload": {"name": vname},
                    "confirm": {"title": f"确认删除数据卷 {vname}？", "message": "数据卷被删除后其中持久化数据不可恢复。"}
                }
            ]
        })

    builtin_nets = {"bridge", "host", "none"}
    net_rows = []
    for line in net_lines:
        cols = line.split("\t")
        while len(cols) < 4:
            cols.append("")
        nid, nname, ndriver, nscope = cols[:4]
        actions = [{"id": "inspect_network", "label": "详情", "style": "secondary", "payload": {"name": nname}}]
        if nname not in builtin_nets:
            actions.append({
                "id": "remove_network",
                "label": "删除",
                "style": "danger",
                "payload": {"name": nname},
                "confirm": {"title": f"确认删除网络 {nname}？", "message": f"将执行 docker network rm {nname}。"}
            })
        net_rows.append({
            "id": nname,
            "selectable": nname not in builtin_nets,
            "cells": {"name": nname, "id": nid[:12], "driver": ndriver, "scope": nscope},
            "rowActions": actions
        })

    blocks = [
        nav_bar("storage_net"),
        {
            "type": "stats_row",
            "items": [
                {"label": "数据卷", "value": str(len(vol_rows)), "tone": "default"},
                {"label": "网络", "value": str(len(net_rows)), "tone": "default"}
            ]
        },
        {
            "type": "action_bar",
            "actions": [
                {
                    "id": "prune_volumes",
                    "label": "清理未使用卷",
                    "style": "danger",
                    "confirm": {"title": "确认清理未使用数据卷？", "message": f"将在 {server_name} 上执行 docker volume prune -f。"}
                },
                {
                    "id": "prune_networks",
                    "label": "清理未使用网络",
                    "style": "secondary",
                    "confirm": {"title": "确认清理未使用网络？", "message": f"将在 {server_name} 上执行 docker network prune -f。"}
                }
            ]
        },
        {
            "type": "table",
            "title": "数据卷 (Volumes)",
            "searchable": True,
            "columns": [
                {"key": "name", "title": "名称"},
                {"key": "driver", "title": "驱动"},
                {"key": "scope", "title": "范围"}
            ],
            "bulkActions": [
                {
                    "id": "batch_remove_volumes",
                    "label": "批量删除卷",
                    "style": "danger",
                    "confirm": {"title": "确认批量删除选中的 {{count}} 个数据卷？", "message": "删除后数据卷中的持久化数据不可恢复。"}
                }
            ],
            "rows": vol_rows
        },
        {
            "type": "table",
            "title": "网络 (Networks)",
            "searchable": True,
            "columns": [
                {"key": "name", "title": "名称"},
                {"key": "id", "title": "ID"},
                {"key": "driver", "title": "驱动"},
                {"key": "scope", "title": "范围"}
            ],
            "bulkActions": [
                {
                    "id": "batch_remove_networks",
                    "label": "批量删除网络",
                    "style": "danger",
                    "confirm": {"title": "确认批量删除选中的 {{count}} 个网络？", "message": "系统内置网络已自动排除，将执行 docker network rm。"}
                }
            ],
            "rows": net_rows
        }
    ]
    if extra_blocks:
        blocks.extend(extra_blocks)
    return {"title": f"Docker · {server_name}", "subtitle": "卷与网络", "refreshAction": "refresh", "blocks": blocks}

def render_system(server_id, server_name, extra_blocks=None):
    dbin = docker_bin()
    info_fmt = "{{.ServerVersion}}\t{{.Driver}}\t{{.CgroupDriver}}\t{{.OperatingSystem}}\t{{.NCPU}}\t{{.MemTotal}}\t{{.ContainersRunning}}/{{.Containers}}\t{{.Images}}"
    df_fmt = "{{.Type}}\t{{.TotalCount}}\t{{.Active}}\t{{.Size}}\t{{.Reclaimable}}"
    cmd = (
        f"{dbin} info --format '{info_fmt}' 2>&1; "
        f"echo '__ORBIT_SPLIT__'; "
        f"{dbin} system df --format '{df_fmt}' 2>&1"
    )
    res = ssh_exec(server_id, cmd)
    raw = res.get("stdout") or ""
    if res.get("exitCode", 0) != 0 and "__ORBIT_SPLIT__" not in raw:
        return render_error_panel(server_name, "system", "无法获取 Docker 系统信息", res.get("stderr") or raw)

    parts = raw.split("__ORBIT_SPLIT__", 1)
    info_line = (parts[0].strip().splitlines() or [""])[0]
    info_cols = info_line.split("\t")
    while len(info_cols) < 8:
        info_cols.append("-")
    ver, driver, cgroup, os_name, ncpu, mem_raw, containers_ratio, images_cnt = info_cols[:8]
    try:
        mem_gb = f"{int(mem_raw) / (1024 ** 3):.1f} GiB"
    except Exception:
        mem_gb = mem_raw

    df_rows = []
    df_lines = [l for l in (parts[1].strip().splitlines() if len(parts) > 1 else []) if l.strip()]
    for idx, line in enumerate(df_lines):
        cols = line.split("\t")
        while len(cols) < 5:
            cols.append("-")
        dtype, total, active, size, reclaim = cols[:5]
        df_rows.append({
            "id": f"df-{idx}",
            "cells": {
                "type": dtype,
                "total": total,
                "active": active,
                "size": size,
                "reclaim": reclaim
            },
            "rowActions": []
        })

    blocks = [
        nav_bar("system"),
        {
            "type": "key_value",
            "title": "Docker Engine 概览",
            "items": [
                {"key": "Engine 版本", "value": ver, "mono": True},
                {"key": "宿主机系统", "value": os_name},
                {"key": "存储 / Cgroup", "value": f"{driver} / {cgroup}", "mono": True},
                {"key": "CPU / 内存", "value": f"{ncpu} 核 / {mem_gb}", "mono": True},
                {"key": "容器 / 镜像", "value": f"运行 {containers_ratio} · 镜像 {images_cnt}", "mono": True}
            ]
        },
        {
            "type": "table",
            "title": "磁盘空间占用 (docker system df)",
            "searchable": False,
            "columns": [
                {"key": "type", "title": "资源类型"},
                {"key": "total", "title": "总数"},
                {"key": "active", "title": "活跃"},
                {"key": "size", "title": "占用空间"},
                {"key": "reclaim", "title": "可回收"}
            ],
            "rows": df_rows
        },
        {
            "type": "action_bar",
            "actions": [
                {"id": "watch_events", "label": "实时事件流", "style": "primary"},
                {
                    "id": "prune_containers",
                    "label": "清理已停止容器",
                    "style": "secondary",
                    "confirm": {"title": "确认清理已停止容器？", "message": "将执行 docker container prune -f。"}
                },
                {
                    "id": "prune_images",
                    "label": "清理悬空镜像",
                    "style": "secondary",
                    "confirm": {"title": "确认清理悬空镜像？", "message": "将执行 docker image prune -f。"}
                },
                {
                    "id": "prune_builder",
                    "label": "清理构建缓存",
                    "style": "secondary",
                    "confirm": {"title": "确认清理 Build Cache？", "message": "将执行 docker builder prune -f，释放构建缓存空间。"}
                },
                {
                    "id": "prune_system",
                    "label": "一键深度清理",
                    "style": "danger",
                    "confirm": {"title": "确认执行一键深度清理？", "message": f"将在 {server_name} 上执行 docker system prune -f，清理所有已停止容器、悬空镜像、未使用网络与构建缓存。"}
                }
            ]
        }
    ]
    if extra_blocks:
        blocks.extend(extra_blocks)
    return {"title": f"Docker · {server_name}", "subtitle": "系统与磁盘清理", "refreshAction": "refresh", "blocks": blocks}

def render_panel(session_ctx, tab=None, extra_blocks=None):
    server_id = (session_ctx or {}).get("serverId") or ""
    server_name = (session_ctx or {}).get("serverName") or "当前主机"
    if not server_id:
        return empty_no_server()

    active_tab = tab or str(storage_get("activeTab", "containers") or "containers")
    if active_tab not in ("containers", "images", "compose", "storage_net", "system"):
        active_tab = "containers"

    if active_tab == "images":
        return render_images(server_id, server_name, extra_blocks)
    if active_tab == "compose":
        return render_compose(server_id, server_name, extra_blocks)
    if active_tab == "storage_net":
        return render_storage_net(server_id, server_name, extra_blocks)
    if active_tab == "system":
        return render_system(server_id, server_name, extra_blocks)
    return render_containers(server_id, server_name, extra_blocks)

def compose_base_cmd(project, config_files):
    dbin = docker_bin()
    p_arg = shlex.quote(project)
    if config_files and config_files != "-" and config_files.endswith((".yml", ".yaml")):
        first_file = config_files.split(",")[0].strip()
        return f"{dbin} compose -f {shlex.quote(first_file)} -p {p_arg}"
    return f"{dbin} compose -p {p_arg}"

def handle(method, params):
    global config
    if method == "initialize":
        config = (params or {}).get("config") or {}
        return {"ok": True}
    if method == "panel.render":
        return render_panel((params or {}).get("sessionContext"))
    if method == "panel.action":
        action_id = (params or {}).get("actionId")
        payload = (params or {}).get("payload") or {}
        ctx = (params or {}).get("sessionContext") or {}
        server_id = ctx.get("serverId") or ""
        dbin = docker_bin()

        if action_id == "switch_tab":
            tab = str(payload.get("tab") or "containers")
            storage_set("activeTab", tab)
            return {"panel": render_panel(ctx, tab=tab)}
        if action_id == "set_filter":
            flt = str(payload.get("filter") or "all")
            storage_set("containerFilter", flt)
            return {"panel": render_panel(ctx, tab="containers")}
        if action_id == "refresh" or not server_id:
            return {"panel": render_panel(ctx)}

        if action_id == "exec_shell":
            name = str(payload.get("name") or payload.get("containerId") or "").strip()
            q = shlex.quote(name)
            return {
                "toast": {"level": "info", "message": f"已向终端插入进入容器 {name} 的交互命令"},
                "insertCommand": f"{dbin} exec -it {q} sh -c 'command -v bash >/dev/null && exec bash || exec sh'"
            }
        if action_id == "follow_logs":
            name = str(payload.get("name") or payload.get("containerId") or "").strip()
            lines = int(config.get("logTailLines", 100) or 100)
            return {
                "toast": {"level": "info", "message": f"已向终端插入 {name} 实时日志命令"},
                "insertCommand": f"{dbin} logs -f --tail {lines} {shlex.quote(name)}"
            }
        if action_id == "logs":
            cid = str(payload.get("containerId") or "").strip()
            name = str(payload.get("name") or cid)
            lines = int(config.get("logTailLines", 100) or 100)
            out = ssh_exec(server_id, f"{dbin} logs --tail {lines} {shlex.quote(cid)} 2>&1")
            log_text = (out.get("stdout") or out.get("stderr") or "(无日志输出)").strip()
            return {
                "panel": render_panel(ctx, tab="containers", extra_blocks=[{
                    "type": "code_block",
                    "title": f"最近 {lines} 行日志 · {name}",
                    "language": "text",
                    "code": log_text
                }])
            }
        if action_id == "inspect_container":
            cid = str(payload.get("containerId") or "").strip()
            name = str(payload.get("name") or cid)
            out = ssh_exec(server_id, f"{dbin} inspect {shlex.quote(cid)} 2>&1")
            raw = (out.get("stdout") or "").strip()
            try:
                arr = json.loads(raw)
                info = arr[0] if isinstance(arr, list) and arr else {}
                state = info.get("State") or {}
                cfg = info.get("Config") or {}
                host_cfg = info.get("HostConfig") or {}
                net_settings = info.get("NetworkSettings") or {}
                nets = net_settings.get("Networks") or {}
                ips = ", ".join(f"{k}:{v.get('IPAddress') or '-'}" for k, v in nets.items()) or "-"
                mounts = info.get("Mounts") or []
                mount_lines = "\n".join(f"{m.get('Source', '')} -> {m.get('Destination', '')} ({m.get('Mode') or 'rw'})" for m in mounts) or "(无挂载卷)"
                cmd_str = " ".join((cfg.get("Entrypoint") or []) + (cfg.get("Cmd") or [])) or "-"
                restart_pol = (host_cfg.get("RestartPolicy") or {}).get("Name") or "no"
                kv_items = [
                    {"key": "容器名 / ID", "value": f"{name} ({str(info.get('Id', cid))[:12]})", "mono": True},
                    {"key": "状态 / 退出码", "value": f"{state.get('Status', '-')} · ExitCode={state.get('ExitCode', '-')} · OOMKilled={state.get('OOMKilled', False)}", "mono": True},
                    {"key": "镜像", "value": str(cfg.get("Image") or "-"), "mono": True},
                    {"key": "网络 IP", "value": ips, "mono": True},
                    {"key": "重启策略", "value": str(restart_pol), "mono": True},
                    {"key": "启动命令", "value": cmd_str, "mono": True},
                    {"key": "环境变量数", "value": str(len(cfg.get("Env") or [])), "mono": True},
                    {"key": "创建时间", "value": str(info.get("Created") or "-")[:19].replace("T", " "), "mono": True}
                ]
                return {
                    "panel": render_panel(ctx, tab="containers", extra_blocks=[
                        {"type": "key_value", "title": f"容器详情 · {name}", "items": kv_items},
                        {"type": "code_block", "title": f"挂载卷 ({len(mounts)})", "language": "text", "code": mount_lines}
                    ])
                }
            except Exception:
                return {
                    "panel": render_panel(ctx, tab="containers", extra_blocks=[{
                        "type": "code_block",
                        "title": f"容器 Inspect · {name}",
                        "language": "json",
                        "code": raw or (out.get("stderr") or "获取详情失败")
                    }])
                }
        if action_id == "container_stats":
            fmt = "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}\t{{.BlockIO}}"
            out = ssh_exec(server_id, f"{dbin} stats --no-stream --format '{fmt}' 2>&1")
            lines = [l for l in (out.get("stdout") or "").strip().splitlines() if l.strip()]
            s_rows = []
            for idx, line in enumerate(lines):
                cols = line.split("\t")
                while len(cols) < 6:
                    cols.append("-")
                s_rows.append({
                    "id": f"stat-{idx}",
                    "cells": {"name": cols[0], "cpu": cols[1], "mem": f"{cols[2]} ({cols[3]})", "io": f"N:{cols[4]} / B:{cols[5]}"},
                    "rowActions": []
                })
            extra = [{
                "type": "table",
                "title": "运行中容器实时资源快照 (docker stats)",
                "searchable": False,
                "columns": [
                    {"key": "name", "title": "容器名"},
                    {"key": "cpu", "title": "CPU"},
                    {"key": "mem", "title": "内存占用"},
                    {"key": "io", "title": "网络 / 磁盘 IO"}
                ],
                "rows": s_rows
            }]
            return {"panel": render_panel(ctx, tab="containers", extra_blocks=extra)}
        if action_id in ("start", "stop", "restart", "remove_container"):
            cid = str(payload.get("containerId") or "").strip()
            name = str(payload.get("name") or cid)
            subcmd = {"start": "start", "stop": "stop", "restart": "restart", "remove_container": "rm"}[action_id]
            label_verb = {"start": "已启动", "stop": "已停止", "restart": "已重启", "remove_container": "已删除"}[action_id]
            out = ssh_exec(server_id, f"{dbin} {subcmd} {shlex.quote(cid)} 2>&1")
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {"level": "success" if ok else "error", "message": f"容器 {name} {label_verb}" if ok else (out.get("stdout") or out.get("stderr") or "操作失败").strip()},
                "panel": render_panel(ctx, tab="containers")
            }
        if action_id == "prune_containers":
            out = ssh_exec(server_id, f"{dbin} container prune -f 2>&1")
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx)
            }
        if action_id == "pull_image":
            img = str(payload.get("image") or "").strip()
            if not img:
                return {"toast": {"level": "warning", "message": "请先输入要拉取的镜像地址"}}
            return {
                "toast": {"level": "info", "message": f"已插入拉取命令：docker pull {img}"},
                "insertCommand": f"{dbin} pull {shlex.quote(img)}"
            }
        if action_id == "image_history":
            ref = str(payload.get("imageRef") or "").strip()
            label = str(payload.get("label") or ref)
            out = ssh_exec(server_id, f"{dbin} history --format '{{{{.CreatedSince}}}}\t{{{{.Size}}}}\t{{{{.CreatedBy}}}}' {shlex.quote(ref)} 2>&1 | head -n 30")
            return {
                "panel": render_panel(ctx, tab="images", extra_blocks=[{
                    "type": "code_block",
                    "title": f"镜像层历史 · {label}",
                    "language": "text",
                    "code": (out.get("stdout") or out.get("stderr") or "(无输出)").strip()
                }])
            }
        if action_id == "image_run_cmd":
            ref = str(payload.get("imageRef") or "").strip()
            return {
                "toast": {"level": "info", "message": "已插入临时运行容器命令模板"},
                "insertCommand": f"{dbin} run -it --rm {shlex.quote(ref)} sh"
            }
        if action_id == "remove_image":
            ref = str(payload.get("imageRef") or "").strip()
            label = str(payload.get("label") or ref)
            out = ssh_exec(server_id, f"{dbin} rmi {shlex.quote(ref)} 2>&1")
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {"level": "success" if ok else "error", "message": f"镜像 {label} 已删除" if ok else (out.get("stdout") or out.get("stderr") or "删除失败").strip()},
                "panel": render_panel(ctx, tab="images")
            }
        if action_id == "prune_images":
            out = ssh_exec(server_id, f"{dbin} image prune -f 2>&1")
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "悬空镜像清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx)
            }
        if action_id in ("compose_up", "compose_restart", "compose_stop", "compose_logs"):
            proj = str(payload.get("project") or "").strip()
            cfiles = str(payload.get("configFiles") or "").strip()
            base = compose_base_cmd(proj, cfiles)
            if action_id == "compose_logs":
                lines = int(config.get("logTailLines", 100) or 100)
                return {
                    "toast": {"level": "info", "message": f"已向终端插入编排项目 {proj} 实时日志命令"},
                    "insertCommand": f"{base} logs -f --tail {lines}"
                }
            sub = {"compose_up": "up -d", "compose_restart": "restart", "compose_stop": "stop"}[action_id]
            out = ssh_exec(server_id, f"{base} {sub} 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {"level": "success" if ok else "error", "message": f"编排项目 {proj} 已执行 {sub}" if ok else (out.get("stdout") or out.get("stderr") or "执行失败").strip()},
                "panel": render_panel(ctx, tab="compose")
            }
        if action_id == "inspect_volume":
            vname = str(payload.get("name") or "").strip()
            out = ssh_exec(server_id, f"{dbin} volume inspect {shlex.quote(vname)} 2>&1")
            return {
                "panel": render_panel(ctx, tab="storage_net", extra_blocks=[{
                    "type": "code_block",
                    "title": f"数据卷详情 · {vname}",
                    "language": "json",
                    "code": (out.get("stdout") or out.get("stderr") or "").strip()
                }])
            }
        if action_id == "remove_volume":
            vname = str(payload.get("name") or "").strip()
            out = ssh_exec(server_id, f"{dbin} volume rm {shlex.quote(vname)} 2>&1")
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {"level": "success" if ok else "error", "message": f"数据卷 {vname} 已删除" if ok else (out.get("stdout") or out.get("stderr") or "删除失败").strip()},
                "panel": render_panel(ctx, tab="storage_net")
            }
        if action_id == "prune_volumes":
            out = ssh_exec(server_id, f"{dbin} volume prune -f 2>&1")
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "未使用卷清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx, tab="storage_net")
            }
        if action_id == "inspect_network":
            nname = str(payload.get("name") or "").strip()
            out = ssh_exec(server_id, f"{dbin} network inspect {shlex.quote(nname)} 2>&1")
            return {
                "panel": render_panel(ctx, tab="storage_net", extra_blocks=[{
                    "type": "code_block",
                    "title": f"网络详情 · {nname}",
                    "language": "json",
                    "code": (out.get("stdout") or out.get("stderr") or "").strip()
                }])
            }
        if action_id == "remove_network":
            nname = str(payload.get("name") or "").strip()
            out = ssh_exec(server_id, f"{dbin} network rm {shlex.quote(nname)} 2>&1")
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {"level": "success" if ok else "error", "message": f"网络 {nname} 已删除" if ok else (out.get("stdout") or out.get("stderr") or "删除失败").strip()},
                "panel": render_panel(ctx, tab="storage_net")
            }
        if action_id == "prune_networks":
            out = ssh_exec(server_id, f"{dbin} network prune -f 2>&1")
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "未使用网络清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx, tab="storage_net")
            }
        if action_id == "prune_builder":
            out = ssh_exec(server_id, f"{dbin} builder prune -f 2>&1")
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "构建缓存清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx, tab="system")
            }
        if action_id == "watch_events":
            return {
                "toast": {"level": "info", "message": "已向终端插入 Docker 实时事件监听命令"},
                "insertCommand": f"{dbin} events"
            }
        if action_id == "prune_unused_images":
            out = ssh_exec(server_id, f"{dbin} image prune -a -f 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "未使用镜像清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx, tab="images")
            }
        if action_id == "prune_system":
            out = ssh_exec(server_id, f"{dbin} system prune -f 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            msg = (out.get("stdout") or "").strip().splitlines()[-1] if (out.get("stdout") or "").strip() else "深度清理完成"
            return {
                "toast": {"level": "success" if ok else "error", "message": msg if ok else (out.get("stderr") or msg)},
                "panel": render_panel(ctx, tab="system")
            }

        raw_ids = payload.get("ids")
        selected_ids = [str(x).strip() for x in raw_ids if str(x).strip()] if isinstance(raw_ids, list) else []
        if action_id in ("batch_start", "batch_stop", "batch_restart", "batch_remove_containers"):
            if not selected_ids:
                return {"toast": {"level": "warning", "message": "请先勾选要操作的容器"}}
            sub = {
                "batch_start": "start",
                "batch_stop": "stop",
                "batch_restart": "restart",
                "batch_remove_containers": "rm -f",
            }[action_id]
            verb = {
                "batch_start": "已批量启动",
                "batch_stop": "已批量停止",
                "batch_restart": "已批量重启",
                "batch_remove_containers": "已批量删除",
            }[action_id]
            args_str = " ".join(shlex.quote(x) for x in selected_ids)
            out = ssh_exec(server_id, f"{dbin} {sub} {args_str} 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {
                    "level": "success" if ok else "error",
                    "message": f"{verb} {len(selected_ids)} 个容器" if ok else (out.get("stdout") or out.get("stderr") or "批量操作失败").strip()
                },
                "panel": render_panel(ctx, tab="containers")
            }
        if action_id in ("batch_remove_images", "batch_force_remove_images"):
            if not selected_ids:
                return {"toast": {"level": "warning", "message": "请先勾选要删除的镜像"}}
            sub = "rmi -f" if action_id == "batch_force_remove_images" else "rmi"
            args_str = " ".join(shlex.quote(x) for x in selected_ids)
            out = ssh_exec(server_id, f"{dbin} {sub} {args_str} 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {
                    "level": "success" if ok else "error",
                    "message": f"已批量删除 {len(selected_ids)} 个镜像" if ok else (out.get("stdout") or out.get("stderr") or "批量删除失败").strip()
                },
                "panel": render_panel(ctx, tab="images")
            }
        if action_id in ("batch_compose_up", "batch_compose_restart", "batch_compose_stop"):
            if not selected_ids:
                return {"toast": {"level": "warning", "message": "请先勾选要操作的编排项目"}}
            sub = {"batch_compose_up": "up -d", "batch_compose_restart": "restart", "batch_compose_stop": "stop"}[action_id]
            cfg_map = storage_get("composeConfigs", {}) or {}
            cmds = [f"{compose_base_cmd(proj, str(cfg_map.get(proj) or ''))} {sub}" for proj in selected_ids]
            out = ssh_exec(server_id, " && ".join(cmds) + " 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {
                    "level": "success" if ok else "error",
                    "message": f"已对 {len(selected_ids)} 个编排项目执行 {sub}" if ok else (out.get("stdout") or out.get("stderr") or "批量执行失败").strip()
                },
                "panel": render_panel(ctx, tab="compose")
            }
        if action_id == "batch_remove_volumes":
            if not selected_ids:
                return {"toast": {"level": "warning", "message": "请先勾选要删除的数据卷"}}
            args_str = " ".join(shlex.quote(x) for x in selected_ids)
            out = ssh_exec(server_id, f"{dbin} volume rm {args_str} 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {
                    "level": "success" if ok else "error",
                    "message": f"已批量删除 {len(selected_ids)} 个数据卷" if ok else (out.get("stdout") or out.get("stderr") or "批量删除失败").strip()
                },
                "panel": render_panel(ctx, tab="storage_net")
            }
        if action_id == "batch_remove_networks":
            if not selected_ids:
                return {"toast": {"level": "warning", "message": "请先勾选要删除的网络"}}
            builtin_nets = {"bridge", "host", "none"}
            safe_ids = [x for x in selected_ids if x not in builtin_nets]
            if not safe_ids:
                return {"toast": {"level": "warning", "message": "内置网络不可删除"}}
            args_str = " ".join(shlex.quote(x) for x in safe_ids)
            out = ssh_exec(server_id, f"{dbin} network rm {args_str} 2>&1", timeout_ms=24000)
            ok = out.get("exitCode", 1) == 0
            return {
                "toast": {
                    "level": "success" if ok else "error",
                    "message": f"已批量删除 {len(safe_ids)} 个网络" if ok else (out.get("stdout") or out.get("stderr") or "批量删除失败").strip()
                },
                "panel": render_panel(ctx, tab="storage_net")
            }

        return {"panel": render_panel(ctx)}
    if method == "command.execute":
        return {"insertCommand": f"{docker_bin()} system df && {docker_bin()} ps -a"}
    if method == "ai.invokeTool":
        ctx = (params or {}).get("sessionContext") or {}
        server_id = ctx.get("serverId") or ""
        if not server_id:
            return {"error": "未连接 SSH 服务器"}
        tool_id = (params or {}).get("toolId") or "docker.ps"
        if tool_id == "docker.system_df":
            out = ssh_exec(server_id, f"{docker_bin()} system df")
        else:
            out = ssh_exec(server_id, f"{docker_bin()} ps -a --format 'table {{{{.Names}}}}\t{{{{.Image}}}}\t{{{{.Status}}}}\t{{{{.Ports}}}}'")
        return {"stdout": out.get("stdout", ""), "exitCode": out.get("exitCode", 0)}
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
