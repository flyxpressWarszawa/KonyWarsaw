"""Install the twelve reviewed MSW text skills, only via the authenticated registry.

No plugin/config edits, dependencies, contact, model calls, or automatic execution.
Private procedure bodies are fetched at runtime and never committed to GitHub.
"""
from __future__ import annotations
import fcntl, hashlib, json, os, re, stat, subprocess, sys, tempfile
from pathlib import Path
SERVICE = "srv-dbltdb9srm7s73ec0v00"
BASE = Path("/var/data/msw-hermes")
HOME = BASE / "home"
PY = BASE / "envs/v0.23.0-2bd378ed1b8d/bin/python"
ROOT = HOME / "skills"
STATE = BASE / "msw-native-polish-procedures-20261215"
GROUP = "msw-procedury-pl-20261215"
VERSION = "msw-pl-2026-12-15-v1"
PINS = {
  "msw-kosztorys-przyjecie": [
    "Przyjęcie kosztorysu i danych do wyceny",
    "ff45622fe061c99d8f1a867cd41ba3c1b5bcb63cc15f7ba0ef3369e17f02eb7d"
  ],
  "msw-kosztorys-kontrola-zakresu": [
    "Kontrola kosztorysu naprawy i zakresu prac",
    "509f45f928aac99d9dc9720aa7f240c65bc2ad77ccc819153e8ea123a4c613eb"
  ],
  "msw-kosztorys-arytmetyka": [
    "Kontrola ilości, stawek, sum i podatku",
    "401b681ad556abeebefd9ede594301278d804f3e9f1789a088705de0a50abfa4"
  ],
  "msw-kosztorys-wycena-szkic": [
    "Sporządzanie wstępnej wyceny naprawy",
    "7992f4073554a50975ba48c0059cb4c25e5c28d7c780438ab81afef3ebb62614"
  ],
  "msw-kosztorys-naprawa-wymiana": [
    "Porównanie naprawy z wymianą",
    "d6ace34ac663ce039a0c1caa3a3bab962cf676e07e211223119333f437a6dfa1"
  ],
  "msw-kosztorys-zmiana-zakresu": [
    "Wycena prac dodatkowych i zmiana zakresu",
    "4f418cbb7b2cad9b6d308bb9306a010c97e13e8b6f9944fc1f044dc43fd8dd3c"
  ],
  "msw-spawanie-wywiad": [
    "Wywiad i dane do wyceny usług spawalniczych",
    "0835d34c2c5a488141b69842e63e7bc6f66fcdca3e72b0f6dc57c56f4b8c7f9b"
  ],
  "msw-spawanie-wycena-ogolna": [
    "Kalkulacja wyceny mobilnego spawacza",
    "b79999164efd768f724ce255af6e5e7c4d1e028c31f12c7d8aa9fa540416624f"
  ],
  "msw-spawanie-brama-furtka": [
    "Wycena spawania i naprawy bramy lub furtki",
    "7f35714ac2d7ba994a96dbea7979c6b6aa1a5538239fb266e7473abf04a4ba5a"
  ],
  "msw-spawanie-konstrukcja": [
    "Wycena spawania ram, balustrad i konstrukcji",
    "e583d2902ff51f987b3fd8642c2afdcd7894095e8d7ad79a2a7b82a5ff1d3e48"
  ],
  "msw-spawanie-bezpieczenstwo": [
    "Kwalifikacja bezpieczeństwa i ograniczenia zlecenia spawalniczego",
    "a3d98085f2a58568e32c0d7e3d4264723ef8e18e1386d852a5506d77b7dd8675"
  ],
  "msw-spawanie-odbior-rozliczenie": [
    "Odbiór i rozliczenie robót spawalniczych",
    "8823806eff13211be4d4d0f2e275c50b1bc4ec7555ce09764edb57247517cf8d"
  ]
}

def require(ok, code):
    if not ok:
        raise ValueError(code)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def real_dir(p):
    return p.is_dir() and p.resolve() == p and p.stat().st_uid == os.geteuid()

def read(p, private=True):
    require(p.resolve() == p, "PATH")
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        s = os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_size <= 1000000 and s.st_uid in (0, os.geteuid()), "FILE")
        if private:
            require(s.st_uid == os.geteuid() and s.st_mode & 0o077 == 0, "MODE")
        return f.read(1000001)

def write(p, raw):
    with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    require(read(p) == raw, "WRITE_READBACK")

def header(name, title):
    return ("---\nname: " + name + "\ndescription: " + json.dumps(title + ". Polska procedura MSW; wyłącznie analiza i szkic do weryfikacji.", ensure_ascii=False) + "\n---\n\n").encode()

def identity(client):
    r = client.call("status")
    require(isinstance(r, dict) and r.get("agentId") == "hermes-render-central" and r.get("paused") is False, "IDENTITY")

def check_response(r):
    require(isinstance(r, dict) and r.get("ok") is True, "RESULT")
    s = r.get("summary", {})
    require(s.get("localVersion") == VERSION and s.get("localProcedures") == len(PINS) and s.get("actionsExecuted") is False and s.get("externalCalls") == 0 and s.get("codeExecution") is False, "SUMMARY")

def collect(client):
    identity(client)
    r = client.call("msw.skills", dict(skill="github", action="run", topic="LOCAL 1"))
    check_response(r)
    require(r.get("total") == len(PINS) and r.get("pages") == 1 and r.get("view") == "LOCAL", "LIST")
    rows = r.get("rows", [])
    require(len(rows) == len(PINS) and {x.get("name") for x in rows} == set(PINS), "NAMES")
    files = {}
    for row in rows:
        name = row["name"]
        title, pin = PINS[name]
        require(row.get("title") == title and row.get("sourceKind") == "MSW_LOCAL" and row.get("sourceVersion") == VERSION and row.get("repo") == "MSW" and row.get("license") == "Procedura własna MSW", "METADATA")
        item = client.call("msw.skills", dict(skill="github", action="run", topic="READ " + name))
        check_response(item)
        require(item.get("view") == "READ" and item.get("name") == name and item.get("title") == title and item.get("repo") == "MSW" and item.get("license") == "Procedura własna MSW" and item.get("sourceKind") == "MSW_LOCAL" and item.get("sourceVersion") == VERSION and item.get("verified") is True and item.get("parts") == 1 and item.get("part") == 1 and item.get("file") == "SKILL.md" and item.get("sha256") == pin, "READ_METADATA")
        body = item.get("text")
        require(isinstance(body, str) and 100 <= len(body) <= 12000 and sha(body.encode()) == pin, "CONTENT_PIN")
        require("\x00" not in body and not re.search(r"(^|\n)\s*```|!\`|\{\{", body), "ACTIVE_CONTENT")
        files[name] = header(name, title) + body.encode()
    identity(client)
    return files

def verify_group(group):
    require(real_dir(group) and {p.name for p in group.iterdir()} == set(PINS), "GROUP")
    for name, (title, pin) in PINS.items():
        d = group / name
        require(real_dir(d) and {p.name for p in d.iterdir()} == {"SKILL.md"}, "SKILL_DIR")
        raw = read(d / "SKILL.md")
        h = header(name, title)
        require(raw.startswith(h) and sha(raw[len(h):]) == pin, "BODY_PIN")

PROBE = r'''
import hashlib,json,sys
from pathlib import Path
from tools.skills_tool import _skill_catalog, skill_view
names=json.loads(sys.argv[1]);group=Path(sys.argv[2]);mode=sys.argv[3]
allrows=_skill_catalog(skip_disabled=True,include_hidden=True)
rows=[r for r in allrows if str(r.get("name","")).lower() in names]
if mode=="absent":
    if rows:raise SystemExit(2)
else:
    enabled=_skill_catalog(skip_disabled=False,include_hidden=False)
    for name,pin in names.items():
        result=[r for r in rows if r.get("name")==name]
        if len(result)!=1 or result[0].get("load_name")!=name or Path(result[0]["path"])!=group/name/"SKILL.md":raise SystemExit(3)
        if sum(r.get("load_name")==name and Path(r["path"])==group/name/"SKILL.md" for r in enabled)!=1:raise SystemExit(4)
        view=json.loads(skill_view(name,preprocess=False))
        if view.get("success") is not True or view.get("name")!=name or view.get("linked_files"):raise SystemExit(5)
        raw=(group/name/"SKILL.md").read_text()
        if view.get("content")!=raw:raise SystemExit(6)
        body=raw.split("---\n\n",1)[1]
        if hashlib.sha256(body.encode()).hexdigest()!=pin:raise SystemExit(7)
print("MSW_LOCAL_SKILLS_PROBE "+json.dumps({"mode":mode,"count":len(rows),"read":len(rows) if mode!="absent" else 0},sort_keys=True))
'''

def probe(home, group, mode):
    env = dict(PATH=str(PY.parent)+":/usr/local/bin:/usr/bin:/bin", HOME=str(home), HERMES_HOME=str(home), LANG="C.UTF-8", HERMES_ENABLE_PROJECT_PLUGINS="0", NO_COLOR="1", PYTHONDONTWRITEBYTECODE="1", TERMINAL_CWD=str(STATE))
    names = {name: pair[1] for name, pair in PINS.items()}
    run = subprocess.run([str(PY), "-I", "-B", "-c", PROBE, json.dumps(names), str(group), mode], cwd=STATE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    prefix = b"MSW_LOCAL_SKILLS_PROBE "
    require(run.returncode == 0 and prefix in run.stdout, "NATIVE_PROBE_" + str(run.returncode))
    out = json.loads(run.stdout.rsplit(prefix, 1)[1].splitlines()[0])
    count = 0 if mode == "absent" else len(PINS)
    require(out == dict(mode=mode, count=count, read=count), "PROBE_RESULT")

def run():
    require(os.getenv("RENDER_SERVICE_ID") == SERVICE, "SERVICE")
    os.umask(0o077)
    require(all(real_dir(p) for p in (BASE, HOME, ROOT, PY.parent)), "BASE")
    STATE.mkdir(mode=0o700, exist_ok=True)
    require(real_dir(STATE), "STATE")
    with os.fdopen(os.open(STATE/"lock", os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW, 0o600), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg = HOME/"config.yaml"
        before = read(cfg)
        dest = ROOT/GROUP
        if os.path.lexists(dest):
            verify_group(dest)
            probe(HOME, dest, "present")
            require(read(cfg) == before, "CONFIG_CHANGED")
            created = False
        else:
            probe(HOME, dest, "absent")
            clientdir = BASE/"msw-ai-registry"
            require(real_dir(clientdir), "CLIENT_DIR")
            require((clientdir/"hermes_panel_client.py").resolve() == clientdir/"hermes_panel_client.py" and (clientdir/"hermes_panel_client.py").is_file() and (clientdir/"hermes_panel_client.py").stat().st_uid == os.geteuid(), "CLIENT")
            sys.path.append(str(clientdir))
            from hermes_panel_client import Client
            files = collect(Client())
            with tempfile.TemporaryDirectory(dir=STATE, prefix="trial-") as td:
                trial = Path(td)
                staged = trial/"skills"/GROUP
                staged.mkdir(parents=True, mode=0o700)
                for name, raw in files.items():
                    d = staged/name
                    d.mkdir(mode=0o700)
                    write(d/"SKILL.md", raw)
                verify_group(staged)
                probe(trial, staged, "present")
                require(read(cfg) == before and not os.path.lexists(dest) and staged.stat().st_dev == ROOT.stat().st_dev, "CONFLICT")
                probe(HOME, dest, "absent")
                require(not os.path.lexists(dest) and read(cfg) == before, "CONFLICT")
                staged.rename(dest)
                try:
                    verify_group(dest)
                    probe(HOME, dest, "present")
                    require(read(cfg) == before, "CONFIG_CHANGED")
                except BaseException:
                    dest.rename(staged)
                    raise
            created = True
        print("MSW_LOCAL_SKILLS VERIFIED "+json.dumps(dict(version=VERSION, nativeEnabled=len(PINS), toolsRead=len(PINS), created=created, configUnchanged=True, actionsExecuted=False, modelCalls=0, costUsd=0), sort_keys=True), flush=True)

if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        msg = str(e)
        print("MSW_LOCAL_SKILLS HOLD "+(msg if type(e) is ValueError and re.fullmatch(r"[A-Z_0-9-]{1,60}", msg) else type(e).__name__), flush=True)
        sys.exit(1)
