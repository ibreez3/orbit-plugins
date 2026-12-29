from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build_registry.py"


def _run_build(root: Path, check: bool = False) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(BUILD_SCRIPT), "--root", str(root)]
    if check:
        cmd.append("--check")
    return subprocess.run(cmd, capture_output=True, text=True)


class BuildRegistryTests(unittest.TestCase):
    def test_real_repository_passes_check(self) -> None:
        res = _run_build(REPO_ROOT, check=True)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

    def test_supports_v1_1_hostwren_official_and_release_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir = root / "plugins" / "com.orbit.testing"
            pdir.mkdir(parents=True)
            (pdir / "manifest.yaml").write_text(
                "apiVersion: orbit.plugin/v1.1\n"
                "id: com.orbit.testing\n"
                "name: Testing Workbench\n"
                "version: 0.1.0\n"
                "minOrbitVersion: 0.2.0\n"
                "author: Hostwren Official\n"
                "description: test\n"
                "runtime:\n"
                "  type: process\n"
                "  lifecycle: daemon\n"
                "  command: bin/orbit-testing-engine\n"
                "permissions:\n"
                "  - panel.render\n",
                encoding="utf-8",
            )
            sha = "a" * 64
            (pdir / "release-artifact.json").write_text(
                json.dumps(
                    {
                        "version": "0.1.0",
                        "downloadUrl": "https://github.com/ibreez3/orbit-plugins/releases/download/com.orbit.testing-v0.1.0/com.orbit.testing-0.1.0.tar.gz",
                        "sha256": sha,
                        "size": 123456,
                    }
                ),
                encoding="utf-8",
            )
            built = _run_build(root, check=False)
            self.assertEqual(built.returncode, 0, built.stderr + built.stdout)
            reg = json.loads((root / "registry.json").read_text(encoding="utf-8"))
            entry = reg["plugins"][0]
            self.assertEqual(entry["id"], "com.orbit.testing")
            self.assertEqual(entry["minOrbitVersion"], "0.2.0")
            self.assertEqual(entry["category"], "接口与功能测试")
            self.assertEqual(entry["icon"], "flask")
            self.assertTrue(entry["official"])
            self.assertEqual(entry["sha256"], sha)
            self.assertEqual(entry["size"], 123456)
            self.assertFalse((root / "dist").exists())

            checked = _run_build(root, check=True)
            self.assertEqual(checked.returncode, 0, checked.stderr + checked.stdout)

    def test_rejects_invalid_release_artifacts(self) -> None:
        base_manifest = (
            "apiVersion: orbit.plugin/v1.1\n"
            "id: com.orbit.testing\n"
            "name: Testing\n"
            "version: 0.1.0\n"
            "author: Hostwren Official\n"
            "runtime:\n"
            "  type: process\n"
            "  command: bin/engine\n"
        )
        bad_cases = [
            {"version": "0.2.0", "downloadUrl": "https://example.com/a.tar.gz", "sha256": "a" * 64, "size": 10},
            {"version": "0.1.0", "downloadUrl": "http://example.com/a.tar.gz", "sha256": "a" * 64, "size": 10},
            {"version": "0.1.0", "downloadUrl": "https://example.com/a.tar.gz", "sha256": "bad", "size": 10},
            {"version": "0.1.0", "downloadUrl": "https://example.com/a.tar.gz", "sha256": "a" * 64, "size": 51 * 1024 * 1024},
            {"version": "0.1.0", "downloadUrl": "https://example.com/a.tar.gz", "sha256": "a" * 64, "size": 0},
            {"version": "0.1.0", "downloadUrl": "https://example.com/a.tar.gz", "sha256": "a" * 64, "size": True},
        ]
        for idx, payload in enumerate(bad_cases):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                pdir = root / "plugins" / "com.orbit.testing"
                pdir.mkdir(parents=True)
                (pdir / "manifest.yaml").write_text(base_manifest, encoding="utf-8")
                (pdir / "release-artifact.json").write_text(json.dumps(payload), encoding="utf-8")
                res = _run_build(root, check=False)
                self.assertNotEqual(res.returncode, 0, f"invalid case #{idx} unexpectedly passed: {payload}")


if __name__ == "__main__":
    unittest.main()
