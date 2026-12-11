import subprocess
import time

from autoswitcher.supervisor import has_bg_shell


def test_bg_shell_heuristic_looks_for_a_bash_tool_shell_among_descendants():
    claude = subprocess.Popen(["sh", "-c", "sh -c 'sleep 5; : shell-snapshots/snapshot-zsh-1.sh'; :"])
    idle = subprocess.Popen(["sh", "-c", "sleep 5; :"])
    try:
        end = time.time() + 3
        while not has_bg_shell(claude.pid) and time.time() < end:
            time.sleep(0.05)
        assert has_bg_shell(claude.pid)
        assert not has_bg_shell(idle.pid)
    finally:
        for p in (claude, idle):
            p.kill()
            p.wait()
