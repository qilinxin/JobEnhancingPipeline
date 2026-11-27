"""Select a native Word renderer or start the Docker renderer when needed."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, sleep

from workflow.context import ROOT

IMAGE = "jobenhancingpipeline-worker:local"


def document_renderer():
    env = os.environ.copy()
    paths = [os.environ.get("JOB_DOCUMENT_TOOL_DIR"), env.get("PATH", ""),
             "/Applications/LibreOffice.app/Contents/MacOS", "/opt/homebrew/bin", "/usr/local/bin",
             str(Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override")]
    env["PATH"] = os.pathsep.join(path for path in paths if path)
    if all(shutil.which(tool, path=env["PATH"]) for tool in ("soffice", "pdftoppm")):
        script = ROOT / "deployment/worker/render_docx.py"
        print("Document renderer: local LibreOffice and Poppler.", flush=True)

        def render(source, output):
            subprocess.run([sys.executable, str(script), str(source), "--output_dir", str(output)],
                           check=True, timeout=240, capture_output=True, env=env)

        return render

    docker = shutil.which("docker", path=env["PATH"])
    if not docker:
        raise RuntimeError("Install LibreOffice and Poppler or make Docker available for document rendering.")

    def docker_ready():
        return subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"],
                              capture_output=True, timeout=10, env=env).returncode == 0

    if not docker_ready():
        app = Path("/Applications/Docker.app")
        desktop = app / "Contents/MacOS/Docker Desktop.app"
        if sys.platform == "darwin" and app.is_dir():
            subprocess.run(["open", str(desktop if desktop.is_dir() else app)], check=True, timeout=15)
            deadline = monotonic() + 90
            while monotonic() < deadline and not docker_ready():
                sleep(3)
        if not docker_ready():
            raise RuntimeError("Docker did not become available for document rendering.")

    if subprocess.run([docker, "image", "inspect", IMAGE], capture_output=True,
                      timeout=15, env=env).returncode:
        subprocess.run([docker, "compose", "--profile", "pipeline", "build", "worker"],
                       cwd=ROOT, check=True, env=env, timeout=1800)

    print("Document renderer: Docker worker image.", flush=True)

    def render(source, output):
        output.mkdir(parents=True, exist_ok=True)
        subprocess.run([docker, "run", "--rm", "--network", "none", "--user",
                        f"{os.getuid()}:{os.getgid()}", "--entrypoint", "render_docx",
                        "--mount", f"type=bind,source={source.resolve()},target=/tmp/{source.name},readonly",
                        "--mount", f"type=bind,source={output.resolve()},target=/rendered",
                        IMAGE, f"/tmp/{source.name}", "--output_dir", "/rendered"],
                       check=True, timeout=240, capture_output=True, env=env)

    return render
