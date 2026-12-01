"""Build pixar-ad-factory-latest.zip from the update zip dropped into incoming/. Runs on GitHub by itself.

The new package = the current package, with the update laid over it (as an editor would unzip an update
over their folder), plus the installer add-ons in addons/. The version comes from the update zip's name.
"""
import io
import re
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PKG = REPO / "pixar-ad-factory-latest.zip"
VER = REPO / "pixar-ad-factory-version.txt"
ADD = REPO / "addons"
TOP = "pixar-ad-factory/"
NOTE_MARK = "**Installed with the Pixar installer.**"
NEVER = (".env", "projects/", "runtime/", "inbox/", ".claude/settings.local.json", "kie-tasks.log", ".sent-log.json")


def read_zip(path, strip_top=True):
    files = {}
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/") and "__MACOSX" not in n and not n.endswith(".DS_Store")]
        prefix = ""
        if strip_top and names:
            first = names[0].split("/")[0] + "/"
            if all(n.startswith(first) for n in names) and not any(n == first.rstrip("/") for n in names):
                # one top folder: drop it, unless it is a factory folder like scripts/ itself
                if first not in ("scripts/", "docs/", "library/", ".claude/", "learnings/", "inbox/"):
                    prefix = first
        for n in names:
            rel = n[len(prefix):] if n.startswith(prefix) else n
            if rel and not rel.startswith(NEVER):
                files[rel] = z.read(n)
    return files


def version_from(name, old):
    m = re.search(r"(\d+(?:\.\d+)+)", name)
    if m:
        return m.group(1)
    parts = (old or "0").split(".")
    parts[-1] = str(int(parts[-1]) + 1) if parts[-1].isdigit() else parts[-1] + ".1"
    return ".".join(parts)


def main():
    incoming = sorted((REPO / "incoming").glob("*.zip"), key=lambda p: p.stat().st_mtime)
    if not incoming:
        print("No update zip in incoming/.")
        return 0
    update = incoming[-1]
    files = read_zip(PKG) if PKG.exists() else {}
    old = files.get("version.txt", b"").decode().strip()
    new_files = read_zip(update)
    if not any(k.startswith("scripts/") for k in new_files) and not any(k.endswith("SKILL.md") for k in new_files):
        sys.exit(f"{update.name} does not look like a Pixar Ad Factory update (no scripts/ and no SKILL.md).")
    files.update(new_files)
    files["scripts/pixar_setup.py"] = (ADD / "pixar_setup.py").read_bytes()
    files["scripts/sendlog.py"] = (ADD / "sendlog.py").read_bytes()
    files.setdefault("learnings/team/README.txt", (ADD / "learnings-team-README.txt").read_bytes())
    claude = files.get("CLAUDE.md", b"").decode("utf-8")
    if NOTE_MARK not in claude:
        note = (ADD / "claude-note.md").read_text(encoding="utf-8").strip() + "\n\n"
        mark = "House rules, always:"
        claude = claude.replace(mark, note + mark, 1) if mark in claude else claude.rstrip() + "\n\n" + note
        files["CLAUDE.md"] = claude.encode("utf-8")
    version = version_from(update.name, old)
    files["version.txt"] = (version + "\n").encode()
    for needed in ("settings.json", "voices.json", "scripts/tools.py", ".claude/skills/pixar/SKILL.md"):
        if needed not in files:
            sys.exit(f"The package would be missing {needed}. Nothing was changed.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(files):
            z.writestr(TOP + rel, files[rel])
    PKG.write_bytes(buf.getvalue())
    VER.write_text(version + "\n", encoding="utf-8")
    for z in incoming:
        z.unlink()
    print(f"Built version {version} (was {old or 'none'}) from {update.name}: {len(files)} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
