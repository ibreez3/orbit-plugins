#!/usr/bin/env python3
import argparse
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
from pathlib import Path


def parse_scalar(raw: str):
    s = raw.strip()
    if not s or s in ("null", "~"):
        return None
    if s == "true":
        return True
    if s == "false":
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [parse_scalar(x) for x in inner.split(",")]
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def load_manifest(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text)
    except Exception:
        pass

    data = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0 and ":" in stripped:
            k, v = stripped.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v:
                data[k] = parse_scalar(v)
                i += 1
            else:
                block = []
                i += 1
                while i < len(lines):
                    nxt = lines[i]
                    if not nxt.strip() or nxt.strip().startswith("#"):
                        i += 1
                        continue
                    nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                    if nxt_indent == 0:
                        break
                    block.append((nxt_indent, nxt.strip()))
                    i += 1
                if block and block[0][1].startswith("- "):
                    items = []
                    for _, item in block:
                        if item.startswith("- ") and ":" not in item[2:]:
                            items.append(parse_scalar(item[2:]))
                    data[k] = items
                else:
                    sub = {}
                    for b_indent, b_text in block:
                        if b_indent == 2 and ":" in b_text and not b_text.startswith("- "):
                            sk, sv = b_text.split(":", 1)
                            sub[sk.strip()] = parse_scalar(sv.strip()) if sv.strip() else True
                    data[k] = sub
        else:
            i += 1
    return data


MAX_ARCHIVE_BYTES = 50 * 1024 * 1024


def infer_category(manifest: dict) -> str:
    pid = manifest.get("id", "")
    runtime_type = (manifest.get("runtime") or {}).get("type", "declarative")
    if "aliyun" in pid or "tencent" in pid or "aws" in pid or "cloud" in pid:
        return "云厂商对接"
    if "docker" in pid or "k8s" in pid or "kube" in pid:
        return "容器与运维"
    if "jmeter" in pid or "perf" in pid or "bench" in pid or "load" in pid:
        return "性能测试"
    if "testing" in pid or "api" in pid:
        return "接口与功能测试"
    if runtime_type == "declarative":
        return "声明式扩展 (L1)"
    return "社区插件"


def infer_icon(manifest: dict) -> str:
    pid = manifest.get("id", "")
    if "docker" in pid:
        return "shippingbox"
    if "tencent" in pid:
        return "cloud.bolt"
    if "aliyun" in pid:
        return "cloud"
    if "log" in pid:
        return "sparkles.rectangle.stack"
    if "jmeter" in pid:
        return "gauge.with.dots.needle.67percent"
    if "testing" in pid:
        return "flask"
    if "k8s" in pid or "kube" in pid:
        return "cube.transparent"
    contributes = manifest.get("contributes") or {}
    if isinstance(contributes, dict):
        panels = contributes.get("panels")
        if isinstance(panels, list) and panels and isinstance(panels[0], dict) and panels[0].get("icon"):
            return str(panels[0]["icon"])
    return "puzzlepiece.extension"


def build_tarball(plugin_dir: Path, out_file: Path, write_file: bool = True) -> tuple[str, int]:
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        files = sorted(
            [
                p
                for p in plugin_dir.rglob("*")
                if (
                    p.is_file()
                    and p.name != ".DS_Store"
                    and "__pycache__" not in p.parts
                    and p.suffix != ".pyc"
                )
            ],
            key=lambda p: p.relative_to(plugin_dir).as_posix(),
        )
        for fpath in files:
            if fpath.is_symlink():
                raise ValueError(f"Symlink is not allowed in plugin package: {fpath}")
            rel = fpath.relative_to(plugin_dir).as_posix()
            raw = fpath.read_bytes()
            info = tarfile.TarInfo(name=rel)
            info.size = len(raw)
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            info.mode = 0o755 if rel.startswith("bin/") else 0o644
            tf.addfile(info, io.BytesIO(raw))

    gz_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_buf, compresslevel=9, mtime=0) as gz:
        gz.write(tar_buf.getvalue())

    payload = bytearray(gz_buf.getvalue())
    if len(payload) > 9:
        payload[9] = 3
    final_bytes = bytes(payload)

    if write_file:
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(final_bytes)
    digest = hashlib.sha256(final_bytes).hexdigest()
    return digest, len(final_bytes)


def main():
    parser = argparse.ArgumentParser(description="Build Orbit plugin packages and registry.json")
    parser.add_argument("--root", default=".", help="Repository root directory")
    parser.add_argument(
        "--base-url",
        default="https://raw.githubusercontent.com/ibreez3/orbit-plugins/main/dist",
        help="Base download URL for dist archives",
    )
    parser.add_argument("--check", action="store_true", help="Validate manifests without failing on timestamp diff")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    plugins_root = root / "plugins"
    dist_root = root / "dist"
    base_url = args.base_url.rstrip("/")

    entries = []
    if not plugins_root.is_dir():
        print(f"Missing plugins directory: {plugins_root}", file=sys.stderr)
        sys.exit(1)

    for pdir in sorted([p for p in plugins_root.iterdir() if p.is_dir() and not p.name.startswith(".")]):
        manifest_path = pdir / "manifest.yaml"
        if not manifest_path.is_file():
            manifest_path = pdir / "manifest.json"
        if not manifest_path.is_file():
            print(f"Missing manifest.yaml/json in {pdir}", file=sys.stderr)
            sys.exit(1)

        manifest = load_manifest(manifest_path)
        for req in ("apiVersion", "id", "name", "version"):
            if not manifest.get(req):
                print(f"Manifest {manifest_path} missing required field: {req}", file=sys.stderr)
                sys.exit(1)
        if manifest["apiVersion"] not in ("orbit.plugin/v1", "orbit.plugin/v1.1"):
            print(f"Unsupported apiVersion in {manifest_path}: {manifest['apiVersion']}", file=sys.stderr)
            sys.exit(1)
        if manifest["id"] != pdir.name:
            print(f"Directory name {pdir.name} must match manifest id {manifest['id']}", file=sys.stderr)
            sys.exit(1)

        pid = str(manifest["id"])
        version = str(manifest["version"])
        release_artifact_path = pdir / "release-artifact.json"
        if release_artifact_path.is_file():
            try:
                artifact = json.loads(release_artifact_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"Invalid {release_artifact_path}: {exc}", file=sys.stderr)
                sys.exit(1)
            art_version = str(artifact.get("version") or "")
            download_url = str(artifact.get("downloadUrl") or "")
            sha256 = str(artifact.get("sha256") or "").lower()
            size_bytes = artifact.get("size")
            if art_version != version:
                print(f"{release_artifact_path} version {art_version!r} does not match manifest version {version!r}", file=sys.stderr)
                sys.exit(1)
            if not download_url.startswith("https://"):
                print(f"{release_artifact_path} downloadUrl must start with https://", file=sys.stderr)
                sys.exit(1)
            if not re.fullmatch(r"[0-9a-f]{64}", sha256):
                print(f"{release_artifact_path} sha256 must be a 64-char hex digest", file=sys.stderr)
                sys.exit(1)
            if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes <= 0 or size_bytes > MAX_ARCHIVE_BYTES:
                print(f"{release_artifact_path} size must be an integer in (0, {MAX_ARCHIVE_BYTES}]", file=sys.stderr)
                sys.exit(1)
        else:
            archive_name = f"{pid}-{version}.tar.gz"
            archive_path = dist_root / archive_name
            sha256, size_bytes = build_tarball(pdir, archive_path, write_file=not args.check)
            if args.check:
                if not archive_path.is_file():
                    print(f"Missing archive {archive_path}", file=sys.stderr)
                    sys.exit(1)
                on_disk_sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
                if on_disk_sha != sha256:
                    print(f"Archive {archive_name} differs from reproducible build; run python3 scripts/build_registry.py", file=sys.stderr)
                    sys.exit(1)
            download_url = f"{base_url}/{archive_name}"

        runtime = manifest.get("runtime") if isinstance(manifest.get("runtime"), dict) else {}
        runtime_type = str(runtime.get("type") or "declarative")
        permissions = manifest.get("permissions") if isinstance(manifest.get("permissions"), list) else []
        author_lower = str(manifest.get("author") or "").lower()

        entries.append(
            {
                "id": pid,
                "name": str(manifest["name"]),
                "version": version,
                "minOrbitVersion": str(manifest.get("minOrbitVersion") or "0.1.10"),
                "author": str(manifest.get("author") or "Community"),
                "category": infer_category(manifest),
                "runtimeType": runtime_type,
                "description": str(manifest.get("description") or ""),
                "icon": infer_icon(manifest),
                "homepage": str(manifest.get("homepage") or f"https://github.com/ibreez3/orbit-plugins/tree/main/plugins/{pid}"),
                "permissions": [str(p) for p in permissions],
                "downloadUrl": download_url,
                "sha256": sha256,
                "size": size_bytes,
                "official": author_lower.startswith("orbit") or author_lower.startswith("hostwren"),
            }
        )

    registry = {
        "schemaVersion": 1,
        "registryName": "Orbit Official Plugins",
        "updatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "plugins": entries,
    }

    reg_path = root / "registry.json"
    if args.check:
        if not reg_path.is_file():
            print("registry.json is missing; run python3 scripts/build_registry.py", file=sys.stderr)
            sys.exit(1)
        existing = json.loads(reg_path.read_text(encoding="utf-8"))
        if existing.get("plugins") != entries:
            print("registry.json is out of date; run python3 scripts/build_registry.py", file=sys.stderr)
            sys.exit(1)
        print(f"OK: validated {len(entries)} plugins.")
    else:
        reg_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Built {len(entries)} plugin packages and updated {reg_path}")


if __name__ == "__main__":
    main()
