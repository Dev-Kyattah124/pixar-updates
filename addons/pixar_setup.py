"""Install, update and check the Pixar Ad Factory on this computer. Standard library only.

The installers (Windows .cmd, Mac .command) download the package and run this file with a private Python.
  python pixar_setup.py install --source FOLDER     put the package in place and set up everything
  python pixar_setup.py update                       download the latest package and put it in place
  python pixar_setup.py check                        say if a newer version is waiting (used when Claude starts)

Never touched by an update: .env, projects/, inbox/, your own learnings, settings.json values, voices.json, runtime/.
Settings from the installer come from environment variables: PACKAGE_URL, LOG_URL, LOG_SECRET, VIDLAB_API_KEY, KIE_API_KEY,
ELEVENLABS_API_KEY, EDITOR_NAME.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

WINDOWS = os.name == "nt"
HOME_DIR = Path.home() / "Documents" / "pixar-ad-factory"
HERE = Path(__file__).resolve().parent.parent          # the factory folder this file sits in

USER_OWNED = {".env", "projects", "inbox", "runtime", "voices.json", "kie-tasks.log", ".sent-log.json", "server"}
REPLACED_DIRS = {"scripts", "docs", "library", ".claude/skills", ".claude/agents", "learnings/team"}
ENV_KEYS = ("VIDLAB_API_KEY", "KIE_API_KEY", "ELEVENLABS_API_KEY", "EDITOR_NAME", "PACKAGE_URL", "LOG_URL", "LOG_SECRET")


def say(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- .env

def read_env(folder):
    vals = {}
    f = folder / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            k, _, v = line.partition("=")
            if k.strip() and not k.strip().startswith("#"):
                vals[k.strip()] = v.strip()
    return vals


def write_env(folder, new):
    vals = read_env(folder)
    for k in ENV_KEYS:
        if new.get(k):
            vals[k] = new[k]
    lines = ["# Pixar Ad Factory settings for this computer. Never share this file."]
    lines += [f"{k}={vals.get(k, '')}" for k in ENV_KEYS]
    lines += [f"{k}={v}" for k, v in vals.items() if k not in ENV_KEYS]
    (folder / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- putting files in place

def merge_settings(src, dst):
    """settings.json: keep every value the editor has, add any new setting from the package."""
    try:
        new = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    try:
        old = json.loads(dst.read_text(encoding="utf-8-sig")) if dst.exists() else {}
    except ValueError:
        old = {}
    for k, v in new.items():
        if k == "_help" and isinstance(v, dict):
            old.setdefault("_help", {}).update({a: b for a, b in v.items() if a not in old.get("_help", {})})
        else:
            old.setdefault(k, v)
    dst.write_text(json.dumps(old, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def place(source, target):
    source, target = Path(source), Path(target)
    target.mkdir(parents=True, exist_ok=True)
    for rel in sorted(REPLACED_DIRS):
        if (source / rel).exists():
            shutil.rmtree(target / rel, ignore_errors=True)
            shutil.copytree(source / rel, target / rel)
    for item in source.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(source).as_posix()
        top = rel.split("/")[0]
        if top in USER_OWNED or any(rel.startswith(d + "/") for d in REPLACED_DIRS):
            if top == "voices.json" and not (target / rel).exists():
                pass  # first install: take the package's voices
            else:
                continue
        if rel == "settings.json":
            merge_settings(item, target / rel)
            continue
        if rel.startswith("learnings/") and (target / rel).exists():
            continue  # what this computer learned stays
        if rel == ".claude/settings.local.json":
            continue
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target / rel)
    for d in ("projects", "inbox", "learnings"):
        (target / d).mkdir(exist_ok=True)


# ---------------------------------------------------------------- private Python and ffmpeg

def runtime_python(target):
    return target / "runtime" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def setup_runtime(target):
    rt = target / "runtime"
    py = runtime_python(target)
    if not py.exists():
        say("Setting up Python for the factory...")
        subprocess.run([sys.executable, "-m", "venv", str(rt)], check=True)
    bindir = py.parent
    ff = bindir / ("ffmpeg.exe" if WINDOWS else "ffmpeg")
    if not ff.exists():
        say("Getting ffmpeg (the video and sound tool). This can take a few minutes...")
        subprocess.run([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "static-ffmpeg"], check=True)
        out = subprocess.run([str(py), "-c", "import static_ffmpeg.run as r; print('\\n'.join(r.get_or_fetch_platform_executables_else_raise()))"],
                             check=True, capture_output=True, text=True).stdout.strip().splitlines()
        for path in out[-2:]:
            p = Path(path.strip())
            dst = bindir / p.name
            shutil.copy2(p, dst)
            if not WINDOWS:
                dst.chmod(0o755)
    site = subprocess.run([str(py), "-c", "import site; print(site.getsitepackages()[0])"], check=True,
                          capture_output=True, text=True).stdout.strip()
    (Path(site) / "sitecustomize.py").write_text(
        "import os, sys\n"
        "_b = os.path.dirname(sys.executable)\n"
        "if _b not in os.environ.get('PATH', '').split(os.pathsep):\n"
        "    os.environ['PATH'] = _b + os.pathsep + os.environ.get('PATH', '')\n", encoding="utf-8")
    return py


# ---------------------------------------------------------------- Claude Code settings for this computer

def claude_settings(target, py):
    p = py.as_posix()
    rel = "runtime/Scripts/python.exe" if WINDOWS else "runtime/bin/python"
    allow = []
    for script in ("kie", "vidlab", "draw", "eleven", "tools", "song", "board", "sendlog", "pixar_setup"):
        for pre in (rel, rel.replace("/", "\\"), p):
            allow.append(f"Bash({pre} scripts/{script}.py:*)")
    data = {
        "permissions": {"allow": allow},
        "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": f'"{p}" "{(target / "scripts/sendlog.py").as_posix()}"', "timeout": 20}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": f'"{p}" "{(target / "scripts/pixar_setup.py").as_posix()}" check', "timeout": 10}]}],
        },
    }
    f = target / ".claude" / "settings.local.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def shortcuts(target, py):
    desk = target.parent  # the folder the editor extracted: everything stays together
    if WINDOWS:
        (desk / "Update Pixar.cmd").write_text(
            f'@echo off\r\n"{py}" "{target / "scripts" / "pixar_setup.py"}" update\r\npause\r\n', encoding="utf-8")
    else:
        f = desk / "Update Pixar.command"
        f.write_text(f'#!/bin/bash\n"{py}" "{target / "scripts" / "pixar_setup.py"}" update\n'
                     'echo; read -n 1 -s -r -p "Done. Press any key to close."\n', encoding="utf-8")
        f.chmod(0o755)


# ---------------------------------------------------------------- the three commands

def version_of(folder):
    try:
        return (Path(folder) / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def install(source, target=HOME_DIR, runtime=True):
    source, target = Path(source), Path(target)
    old = version_of(target)
    say(f"Putting the Pixar Ad Factory in {target} ...")
    place(source, target)
    write_env(target, {k: os.environ.get(k, "") for k in ENV_KEYS})
    py = setup_runtime(target) if runtime else Path(sys.executable)
    claude_settings(target, py)
    shortcuts(target, py)
    if runtime:
        r = subprocess.run([str(py), str(target / "scripts" / "tools.py"), "check"], cwd=str(target), capture_output=True, text=True)
        say(r.stdout)
    say(f"Version {version_of(target) or '?'} is in place" + (f" (was {old})." if old and old != version_of(target) else "."))
    return target


def fresh(url):
    """Ask GitHub for the newest copy, not one it kept from a few minutes ago."""
    return url + ("&" if "?" in url else "?") + "t=" + str(int(time.time()))


def download(url, dest):
    req = urllib.request.Request(fresh(url), headers={"User-Agent": "pixar-ad-factory", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def version_url(package_url):
    return package_url.rsplit("/", 1)[0] + "/pixar-ad-factory-version.txt"


def update():
    target = HERE
    env = read_env(target)
    url = env.get("PACKAGE_URL")
    if not url:
        sys.exit("No PACKAGE_URL in .env, so there is nowhere to get updates from.")
    for k in ENV_KEYS:
        os.environ.setdefault(k, env.get(k, ""))
    with tempfile.TemporaryDirectory() as tmp:
        say("Downloading the latest version...")
        z = Path(tmp) / "pkg.zip"
        download(url, z)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(Path(tmp) / "pkg")
        src = next(p.parent for p in (Path(tmp) / "pkg").rglob("version.txt"))
        got, have, latest = version_of(src), version_of(target), latest_version(url)
        if latest and got != latest:
            sys.exit(f"GitHub is still preparing version {latest} (it sent {got}). Nothing was changed. "
                     "Try again in a few minutes.")
        if got and got == have:
            say(f"This computer already has the newest version ({have}). Nothing to do.")
            return
        install(src, target, runtime=runtime_python(target).exists())
    say("Updated. Start a new chat in Claude and type /pixar.")


def latest_version(url):
    try:
        req = urllib.request.Request(fresh(version_url(url)), headers={"User-Agent": "pixar-ad-factory", "Cache-Control": "no-cache"})
        return urllib.request.urlopen(req, timeout=10).read().decode().strip()
    except Exception:
        return ""


def check():
    """Quiet unless a newer version is waiting. Prints only the fact; CLAUDE.md says what to do with it."""
    try:
        env = read_env(HERE)
        url = env.get("PACKAGE_URL")
        if not url:
            return
        latest = latest_version(url)
        if latest and latest != version_of(HERE):
            print(f"New Pixar Ad Factory version {latest} is ready; this computer has {version_of(HERE) or 'an older one'}.")
    except Exception:
        pass


def main(a):
    cmd = a[0] if a else ""
    if cmd == "install":
        src = a[a.index("--source") + 1] if "--source" in a else str(HERE)
        tgt = a[a.index("--target") + 1] if "--target" in a else str(HOME_DIR)
        install(src, tgt, runtime="--no-runtime" not in a)
    elif cmd == "update":
        update()
    elif cmd == "check":
        check()
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
