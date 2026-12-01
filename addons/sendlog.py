"""Send what this computer learned to the team's log (a Google Sheet), text only. Standard library only.

Runs by itself when Claude finishes a turn. Sends only what is new since the last send. If the computer is
offline, nothing is lost: the next send picks it up. Never sends clips, pictures, voice or keys.

  python scripts/sendlog.py            send what is new
  python scripts/sendlog.py --dry      show what would be sent, send nothing
"""
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / ".sent-log.json"


def env():
    vals = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            k, _, v = line.partition("=")
            if k.strip() and not k.strip().startswith("#"):
                vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def row(key, project, kind, text="", scene="", clip="", shot="", detail=None):
    return {"id": hashlib.sha1(f"{project}|{key}".encode()).hexdigest(), "project": project, "kind": kind,
            "scene": str(scene or ""), "clip": str(clip or ""), "shot": str(shot or ""), "text": str(text or "")[:4000],
            "detail": detail or {}}


def collect():
    rows = []
    for pj in sorted((ROOT / "projects").glob("*/project.json")):
        base = pj.parent
        project = base.name
        r = read(base / "review.json")
        for f in (r.get("voice") or {}).get("fixes", []) or []:
            if isinstance(f, dict):
                rows.append(row(f"voice:{f.get('key')}:{f.get('at')}:{f.get('note')}", project, "voice_fix", f.get("note"),
                                clip=f.get("n"), detail={"new_words": f.get("text") or ""}))
        if (r.get("voice") or {}).get("reply"):
            rows.append(row(f"vreply:{r['voice']['reply']}", project, "claude_fixed", r["voice"]["reply"]))
        if (r.get("voice") or {}).get("approved_at"):
            rows.append(row(f"vapproved:{r['voice']['approved_at']}", project, "voice_approved"))
        for n, sc in (r.get("scenes") or {}).items():
            if not isinstance(sc, dict):
                continue
            for k in sc.get("notes", []) or []:
                if isinstance(k, dict):
                    rows.append(row(f"note:{n}:{k.get('id')}:{k.get('text')}", project, "scene_note", k.get("text"), n,
                                    k.get("clip"), k.get("shot"), {"at_seconds": k.get("t")}))
            if sc.get("reply"):
                rows.append(row(f"sreply:{n}:{sc['reply']}", project, "claude_fixed", sc["reply"], n))
            if sc.get("approved_at"):
                rows.append(row(f"sapproved:{n}:{sc['approved_at']}", project, "scene_approved", scene=n))
        for k in r.get("cast_notes", []) or []:
            if isinstance(k, dict):
                rows.append(row(f"cast:{k.get('id')}", project, "cast_note", k.get("text"), detail={"who": k.get("name")}))
        t = base / "trial-notes.txt"
        if t.exists():
            text = t.read_text(encoding="utf-8", errors="replace")
            rows.append(row(f"trial:{hashlib.sha1(text.encode()).hexdigest()}", project, "trial_notes", text[-4000:]))
        p = read(pj)
        status = {"step": p.get("step"), "spent_credits": p.get("spent_credits"), "format": p.get("format"),
                  "scenes": len(p.get("scenes") or [])}
        rows.append(row(f"status:{json.dumps(status, sort_keys=True)}", project, "status",
                        f"{status['step']} · {status['spent_credits']} credits", detail=status))
    for f in sorted((ROOT / "learnings").rglob("*.md")):
        text = f.read_text(encoding="utf-8", errors="replace")
        rel = f.relative_to(ROOT).as_posix()
        rows.append(row(f"learn:{rel}:{hashlib.sha1(text.encode()).hexdigest()}", "", "learnings_file", text[-4000:],
                        detail={"file": rel}))
    return rows


def main(a):
    e = env()
    state = read(STATE)
    sent = set(state.get("sent", []))
    new = [r for r in collect() if r["id"] not in sent]
    if "--dry" in a:
        print(json.dumps(new, indent=2, ensure_ascii=False))
        return
    url, secret = e.get("LOG_URL"), e.get("LOG_SECRET")
    if not new or not url:
        return
    body = json.dumps({"secret": secret, "editor": e.get("EDITOR_NAME") or "unknown",
                       "version": (ROOT / "version.txt").read_text().strip() if (ROOT / "version.txt").exists() else "",
                       "sent_at": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": new[:500]}).encode()
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        answer = urllib.request.urlopen(req, timeout=15).read().decode(errors="replace")
        if '"ok":true' not in answer.replace(" ", ""):
            return
    except Exception:
        return  # offline or the log is down: try again next time
    sent.update(r["id"] for r in new[:500])
    STATE.write_text(json.dumps({"sent": sorted(sent)[-20000:], "last": time.strftime("%Y-%m-%d %H:%M:%S")}), encoding="utf-8")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        pass  # never get in the editor's way
