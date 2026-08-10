"""Hotfixes from Astra Log 2026-08-03 analysis. One-shot patcher."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)


def patch_artificer() -> None:
    p = ROOT / "artificer.py"
    text = p.read_text(encoding="utf-8")
    old = (
        '            log.info(f"Executing {os.path.basename(filepath)} in sandbox…")\n'
        "            env = self._tool_execution_env() if self._is_tool_path(filepath) else None\n"
        '            return self._run([sys.executable, filepath] + script_args, "File Execution", env=env)'
    )
    new = (
        '            log.info(f"Executing {os.path.basename(filepath)} in sandbox…")\n'
        "            # HOTFIX 2026-08-03: EXPERIMENT under paper/experiments must see\n"
        "            # project-root astra_tools (topology/betti). cwd=workspace alone\n"
        "            # only found astra_workspace/astra_tools (fractals only) ->\n"
        "            # ModuleNotFoundError astra_tools.topology thrash (15x).\n"
        "            try:\n"
        "                self._sync_astra_tools_into_workspace()\n"
        "            except Exception as _sync_e:  # noqa: BLE001\n"
        '                log.debug(f"astra_tools workspace sync skipped: {_sync_e}")\n'
        "            env = self._tool_execution_env()\n"
        '            return self._run([sys.executable, filepath] + script_args, "File Execution", env=env)'
    )
    if old not in text:
        raise SystemExit("artificer _exec_file block not found")
    text = text.replace(old, new, 1)

    marker = (
        "    def _tool_execution_env(self) -> dict:\n"
        "        env = os.environ.copy()\n"
        "        project_root = os.path.dirname(os.path.abspath(self.tools_dir))\n"
        "        roots = [\n"
        "            project_root,\n"
        "            os.path.abspath(self.tools_dir),\n"
        "            os.path.abspath(self.workspace),\n"
        "        ]\n"
        '        existing = env.get("PYTHONPATH", "")\n'
        "        if existing:\n"
        "            roots.append(existing)\n"
        '        env["PYTHONPATH"] = os.pathsep.join(roots)\n'
        "        return env"
    )
    helper = marker + '''

    def _sync_astra_tools_into_workspace(self) -> None:
        """Copy project-root astra_tools/*.py into workspace/astra_tools.

        Live 2026-08-03: EXPERIMENT runs with cwd=workspace. Incomplete
        workspace/astra_tools (fractals only) made topology imports fail while
        root astra_tools/topology.py existed. Keep both trees aligned.
        """
        import shutil
        project_root = os.path.dirname(os.path.abspath(self.tools_dir))
        src = os.path.join(project_root, "astra_tools")
        if not os.path.isdir(src):
            src = os.path.abspath(self.tools_dir)
        dst = os.path.join(os.path.abspath(self.workspace), "astra_tools")
        if not os.path.isdir(src):
            return
        os.makedirs(dst, exist_ok=True)
        for name in os.listdir(src):
            if not name.endswith(".py"):
                continue
            s, d = os.path.join(src, name), os.path.join(dst, name)
            try:
                if (not os.path.exists(d)) or (
                    os.path.getmtime(s) > os.path.getmtime(d)
                ):
                    shutil.copy2(s, d)
            except OSError:
                pass'''
    if marker not in text:
        raise SystemExit("artificer _tool_execution_env not found")
    if "_sync_astra_tools_into_workspace" not in text:
        text = text.replace(marker, helper, 1)
    p.write_text(text, encoding="utf-8")
    print("OK artificer.py")


def patch_direct_model() -> None:
    p = ROOT / "direct_model.py"
    t = p.read_text(encoding="utf-8")
    old = (
        "    if local_arch:\n"
        "        try:\n"
        "            import torch\n"
        "            free, total = torch.cuda.mem_get_info()\n"
        "            # 1.5B bf16 needs ~3GB+ headroom; 7B 4-bit leaves ~1.5G after load\n"
        "            if free < 3.5e9:\n"
        '                return "cpu"\n'
        "        except Exception:\n"
        '            return "cpu"\n'
        '    return "cuda"'
    )
    new = (
        "    if local_arch:\n"
        "        # HOTFIX 2026-08-03: never co-locate 1.5B repeng with local 7B on ~8GB.\n"
        "        # Log: CUDA OOM mid-chat then empty_cache poisoned; neural link severed.\n"
        '        return "cpu"\n'
        '    return "cuda"'
    )
    if old not in t:
        raise SystemExit("repeng device block not found")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    print("OK direct_model.py")


def patch_local_architect() -> None:
    p = ROOT / "local_architect.py"
    t = p.read_text(encoding="utf-8")
    old = (
        "            import gc\n"
        "            gc.collect()\n"
        "            torch.cuda.empty_cache()\n"
        "\n"
        '            want_4bit = os.environ.get("ASTRA_LORA_4BIT", "1") == "1"'
    )
    new = (
        "            import gc\n"
        "            gc.collect()\n"
        "            # HOTFIX 2026-08-03: after CUDA OOM, empty_cache itself can raise\n"
        "            # and block reload forever (log: load failed on empty_cache).\n"
        "            try:\n"
        "                torch.cuda.empty_cache()\n"
        "            except Exception as _ce:  # noqa: BLE001\n"
        '                log.warn(f"[ARCHITECT_LOCAL] empty_cache failed ({_ce}); "\n'
        '                         "continuing load attempt")\n'
        "\n"
        '            want_4bit = os.environ.get("ASTRA_LORA_4BIT", "1") == "1"'
    )
    if old not in t:
        raise SystemExit("architect empty_cache block not found")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    print("OK local_architect.py")


def reset_stall() -> None:
    p = ROOT / "tools" / "novel_queue.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    st["stall_count"] = 0
    st["last_force"] = ""
    p.write_text(json.dumps(st, indent=2) + "\n", encoding="utf-8")
    print("OK stall reset")


def sync_tools() -> None:
    src = ROOT / "astra_tools"
    dst = ROOT / "astra_workspace" / "astra_tools"
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.glob("*.py"):
        shutil.copy2(f, dst / f.name)
        print("synced", f.name)


def smoke() -> None:
    # import as workspace experiment would
    ws = ROOT / "astra_workspace"
    sys.path[:0] = [str(ROOT), str(ws)]
    os.chdir(ws)
    from astra_tools.topology import dominant_b0, b0_curve  # noqa: WPS433
    from astra_tools.fractals import sierpinski  # noqa: WPS433

    pts = sierpinski(9000, seed=44)
    b0 = dominant_b0(pts)
    curve = b0_curve(pts, radii=8)
    print(f"smoke family_switch b0={b0} curve0={curve[0]} n={len(pts)}")


def main() -> None:
    patch_artificer()
    patch_direct_model()
    patch_local_architect()
    sync_tools()
    reset_stall()
    import py_compile

    for name in ("artificer.py", "direct_model.py", "local_architect.py"):
        py_compile.compile(str(ROOT / name), doraise=True)
        print("compile", name)
    smoke()
    print("ALL HOTFIXES APPLIED")


if __name__ == "__main__":
    main()
