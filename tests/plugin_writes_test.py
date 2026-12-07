import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class PluginWrites(unittest.TestCase):
    def test_lazy_imports_leave_the_installation_untouched(self):
        source = Path(__file__).resolve().parents[1] / "bin"
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / "plugins" / "omafile" / "bin"
            plugin.mkdir(parents=True)
            for name in ("omafile-helper", "sevenzip.py", "sevenzip_layers.py", "linkoding.py"):
                shutil.copyfile(source / name, plugin / name)
            before = sorted(plugin.rglob("*"))
            reqs = [{"op": "sevenzip", "action": "closeInside", "id": 1, "path": "/missing"},
                    {"op": "linkoder", "id": 2, "path": "relative"}]
            env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX", "PYTHONPATH")}
            cache = Path(tmp) / "cache"
            env["XDG_CACHE_HOME"] = str(cache)
            result = subprocess.run([sys.executable, str(plugin / "omafile-helper")], cwd=plugin, env=env,
                                    input="".join(json.dumps(r) + "\n" for r in reqs), capture_output=True,
                                    text=True, check=True, timeout=15)
            replies = {m["id"]: m for m in map(json.loads, result.stdout.splitlines())}
            self.assertEqual(replies[1]["t"], "done")
            self.assertEqual(replies[2]["code"], "EINVAL")
            self.assertEqual(sorted(plugin.rglob("*")), before)
            cached = {p.name.split(".")[0] for p in (cache / "omafile" / "pycache").rglob("*.pyc")}
            self.assertTrue({"sevenzip", "sevenzip_layers", "linkoding"} <= cached, cached)
