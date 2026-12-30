"""Run with the target Python (-I) after installing the distribution into a fresh venv."""
import subprocess
import sys
import sysconfig
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import effectonce


def check(workdir, command, expected, marker):
    result = subprocess.run(command, cwd=workdir, capture_output=True, text=True, timeout=60)
    print(" ".join(map(str, command)), f"(exit {result.returncode})")
    print(result.stdout, end="")
    if result.returncode != expected or marker not in result.stdout:
        raise SystemExit(f"Expected exit {expected} and {marker!r}. {result.stderr}")


if __name__ == "__main__":
    module = Path(effectonce.__file__).resolve()
    if not module.is_relative_to(Path(sysconfig.get_path("purelib")).resolve()):
        raise SystemExit(f"Unexpected import location: {module}")
    if version("effectonce") != effectonce.__version__:
        raise SystemExit("Distribution and module versions differ")
    print("Installed", effectonce.__version__, module)
    cli = Path(sysconfig.get_path("scripts")) / ("effectonce.exe" if sys.platform == "win32" else "effectonce")
    base = [sys.executable, "-I", "-m", "effectonce"]
    with TemporaryDirectory() as workdir:
        check(workdir, [cli, "--help"], 0, "usage: effectonce")
        for policy, code, status, detail in (
            ("guard", 0, "PASS (1/1 effects)", "reused receipt"),
            ("naive", 1, "FAILED CHECKS (effects_match)", "Key changed across writes"),
        ):
            check(workdir, [*base, "run", "--case", "R03", "--policy", policy, "--seed", "7"], code, status)
            trace = Path(".effectonce", "runs", f"R03-{policy}-s7.json")
            check(workdir, [*base, "report", trace], code, "PASSED" if code == 0 else "FAILED CHECKS")
            html = (Path(workdir) / trace.with_suffix(".html")).read_text(encoding="utf-8")
            if detail not in html:
                raise SystemExit(f"Missing report detail: {detail}")
        check(workdir, [*base, "run", "--case", "R08", "--policy", "guard", "--seed", "7"], 0, "PASS (2/2 effects)")
