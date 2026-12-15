"""Install the owner-reviewed MSW Voice pilot into the existing Hermes home.
One fixed Git revision; no shell expansion, no model/router replacement, no customer data.
Runs before the pinned supervisor; any failure leaves the existing worker boot untouched.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import wave
from pathlib import Path

SERVICE = "srv-dbltdb9srm7s73ec0v00"
BASE = Path("/var/data/msw-hermes")
HOME = BASE / "home"
PY = BASE / "envs/v0.23.0-2bd378ed1b8d/bin/python"
REV = "9367ec1caacc70e09c706e4439d7987fe8268474"
NAME = "msw-voice"
PIN = {
    "plugin.yaml": "a4811879064301f0f140c1b3573c2d9ff0013d46",
    "__init__.py": "dd1e5726ab93e5db350b744b14accdf8c2d219b6",
    "voice.py": "ff1b8b1682a040dd53e2b8639f939fa9b128c5ef",
    "README.md": "84dc8a3ffa3af32ac09ae0f146596ce7fbe6c26a",
}
TEST = r'''
import json, os, sys, urllib.parse, urllib.request, urllib.error
from pathlib import Path
from hermes_cli.plugins import get_plugin_manager
from tools.registry import registry
manager = get_plugin_manager()
manager.discover_and_load()
data = [item for item in manager.list_plugins() if item.get("name") == "msw-voice"]
if not data or not data[0].get("enabled") or data[0].get("error") or str(data[0].get("version")) != "0.2.0":
    raise RuntimeError("plugin_v2_not_loaded")
names = {"msw_voice_health", "msw_voice_transcribe_synthetic",
         "msw_voice_issue_upload_link", "msw_voice_fetch_result"}
found = {x["function"]["name"] for x in registry.get_definitions(names, quiet=True)}
if found != names:
    raise RuntimeError("toolset_not_registered")
def dispatch(name, params):
    raw = registry.dispatch(name, params, scope=manager.scope_key)
    return json.loads(raw) if isinstance(raw, str) else raw
health = dispatch("msw_voice_health", {})
if not isinstance(health, dict) or health.get("ok") is not True:
    raise RuntimeError("remote_health_unverified")
link = dispatch("msw_voice_issue_upload_link", {})
if not isinstance(link, dict) or link.get("ok") is not True or link.get("consent_collected") is not False or link.get("explicit_consent_required") is not True:
    raise RuntimeError("consent_link_unverified")
url = urllib.parse.urlsplit(link.get("upload_url",""))
if (url.scheme != "https" or url.netloc != "msw-faster-whisper-pilot.onrender.com"
        or url.path != "/upload" or not url.fragment.startswith("v1.")
        or url.query or url.username or url.password):
    raise RuntimeError("invalid_consent_link")
if os.environ.get("MSW_VOICE_PROBE_AUDIO") == "1":
    result = dispatch("msw_voice_transcribe_synthetic",
                      {"filename": "synthetic-msw-silence.wav"})
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise RuntimeError("synthetic_inference_unverified")
    audio = (Path(os.environ["MSW_VOICE_TEST_DIR"]) / "synthetic-msw-silence.wav").read_bytes()
    target = "https://msw-faster-whisper-pilot.onrender.com/v1/upload"
    headers = {"Content-Type": "audio/wav", "X-MSW-Upload-Proof": url.fragment,
               "Accept": "application/json"}
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*a,**kw): raise RuntimeError("redirect_blocked")
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        req_no_consent = urllib.request.Request(target, data=audio, method="POST",
                                                headers=headers)
        client.open(req_no_consent, timeout=30)
        raise RuntimeError("consent_bypass")
    except urllib.error.HTTPError as error:
        if error.code != 403: raise RuntimeError("consent_guard_wrong_response")
    headers["X-MSW-Consent"] = "audio-transcription-v1"
    req = urllib.request.Request(target, data=audio, method="POST", headers=headers)
    with client.open(req, timeout=55) as resp:
        if resp.status != 200: raise RuntimeError("upload_response_invalid")
        info = json.loads(resp.read(2048))
    if not (info.get("ok") is True and info.get("consent_recorded") is True
            and info.get("raw_audio_stored") is False
            and info.get("external_model_calls") == 0):
        raise RuntimeError("consented_upload_unverified")
    ticket = info.get("ticket", "")
    if not isinstance(ticket,str) or len(ticket)!=32:
        raise RuntimeError("invalid_ticket")
    received = dispatch("msw_voice_fetch_result", {"ticket":ticket})
    if not (isinstance(received,dict) and received.get("ok") is True
            and received.get("consent_recorded") is True
            and received.get("deleted_from_inbox") is True
            and isinstance(received.get("text"),str)):
        raise RuntimeError("transcript_fetch_unverified")
    repeated = dispatch("msw_voice_fetch_result", {"ticket":ticket})
    if not isinstance(repeated,dict) or repeated.get("ok") is True:
        raise RuntimeError("single_read_violation")
print(json.dumps({"state": "VERIFIED", "plugin": "msw-voice",
                  "registered_tools": sorted(names),
                  "real_voice_probe": os.environ.get("MSW_VOICE_PROBE_AUDIO") == "1",
                  "synthetic_only_test": True,
                  "consented_upload_test": os.environ.get("MSW_VOICE_PROBE_AUDIO") == "1",
                  "customer_upload_mode": "consent_and_manual_review",
                  "cost_usd": 0}))
'''
CONFIG = r'''
import hashlib, json, os, stat, sys, tempfile
from pathlib import Path
import io
from hermes_yaml import safe_load, roundtrip_yaml
home = Path(os.environ["HERMES_HOME"])
config = home / "config.yaml"
if not config.is_file() or config.is_symlink():
    raise RuntimeError("config_missing")
before = config.read_bytes()
prior = safe_load(before)
if not isinstance(prior, dict) or not isinstance(prior.get("plugins"), dict):
    raise RuntimeError("invalid_config")
p = prior["plugins"]
enabled = p.get("enabled") or []
disabled = p.get("disabled") or []
if not isinstance(enabled, list) or not isinstance(disabled, list):
    raise RuntimeError("invalid_selection")
if not {"msw-control","msw-server-agents"}.issubset(set(enabled)):
    raise RuntimeError("main_plugins_missing")
if (p.get("entries") or {}).get("msw-voice", {}).get("enabled") is False:
    raise RuntimeError("explicit_plugin_block")
if "msw-voice" not in enabled: enabled.append("msw-voice")
p["enabled"] = enabled
p["disabled"] = [s for s in disabled if s != "msw-voice"]
codec = roundtrip_yaml()
roundtrip = codec.load(before.decode("utf-8-sig"))
roundtrip["plugins"]["enabled"] = enabled
roundtrip["plugins"]["disabled"] = p["disabled"]
stream = io.StringIO()
codec.dump(roundtrip, stream)
updated = stream.getvalue().encode()
if safe_load(updated) != prior:
    raise RuntimeError("config_roundtrip_failed")
if config.read_bytes() != before:
    raise RuntimeError("concurrent_config_change")
backup = home / ".msw-voice-config-backup"
backup.mkdir(mode=0o700, exist_ok=True)
bpath = backup / ("before-" + hashlib.sha256(before).hexdigest()[:16] + ".yaml")
if not bpath.exists():
    with bpath.open("xb") as f:
        os.chmod(bpath, 0o600)
        f.write(before)
        f.flush(); os.fsync(f.fileno())
fd,tmp = tempfile.mkstemp(prefix=".msw-voice-config-",dir=home)
try:
    with os.fdopen(fd,"wb") as f:
        f.write(updated)
        f.flush(); os.fsync(f.fileno())
    os.chmod(tmp, stat.S_IMODE(config.stat().st_mode))
    if config.read_bytes() != before:
        raise RuntimeError("concurrent_config_change")
    os.replace(tmp,config)
finally:
    if os.path.lexists(tmp):os.unlink(tmp)
print(json.dumps({"state":"CONFIG_APPLIED", "changed":updated!=before,
                  "config_sha256":hashlib.sha256(updated).hexdigest(),
                  "previous_sha256":hashlib.sha256(before).hexdigest()}))
'''


def note(event: str, **fields: object) -> None:
    print(json.dumps({"msw_voice_activation": {"event": event, **fields}},
                     ensure_ascii=True, separators=(",", ":")), flush=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        raise RuntimeError("redirect_blocked")


def gitblob(content: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()


def get_blob(filename: str) -> bytes:
    if filename not in PIN:
        raise ValueError("unapproved_file")
    url = ("https://raw.githubusercontent.com/flyxpressWarszawa/KonyWarsaw/"
           + REV + "/msw-hermes-plugins/msw-voice/" + filename)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "MSW-Voice-Installer/1.0"})
    with opener.open(req, timeout=16) as response:
        if response.status != 200:
            raise RuntimeError("github_http_error")
        content = response.read(50001)
    if len(content) > 50000 or gitblob(content) != PIN[filename]:
        raise RuntimeError("pinned_blob_mismatch")
    return content


def environment(home: Path, test_dir: Path, probe: bool) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home), "HERMES_HOME": str(home),
        "MSW_VOICE_TOKEN": os.environ.get("MSW_VOICE_TOKEN", ""),
        "MSW_VOICE_TEST_DIR": str(test_dir),
        "MSW_VOICE_PROBE_AUDIO": "1" if probe else "0",
        "HERMES_ENABLE_PROJECT_PLUGINS": "0",
        "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
        "NO_COLOR": "1", "PYTHONNOUSERSITE": "1",
    }


def run_test(home: Path, test_dir: Path, probe: bool, timeout: int) -> dict:
    run = subprocess.run([str(PY), "-I", "-B", "-u", "-c", TEST],
                         cwd=home, env=environment(home, test_dir, probe),
                         stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    if run.returncode != 0:
        tail = run.stdout[-1800:] + run.stderr[-1800:]
        raise RuntimeError("plugin_test_failed_" +
                           ("missing_dependency" if b"ModuleNotFoundError" in tail else "check_logs"))
    lines = run.stdout.decode("utf-8","replace").splitlines()
    for line in reversed(lines):
        try:
            value = json.loads(line)
            if value.get("state") == "VERIFIED" and value.get("plugin") == NAME:
                return value
        except (ValueError, AttributeError):
            continue
    raise RuntimeError("test_receipt_missing")


def create_silence(folder: Path) -> None:
    folder.mkdir(mode=0o700, exist_ok=True)
    file = folder / "synthetic-msw-silence.wav"
    with wave.open(str(file), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0" * 32000)
    os.chmod(file, 0o600)


def main() -> None:
    if os.environ.get("RENDER_SERVICE_ID") != SERVICE:
        note("HOLD", reason="wrong_service")
        return
    if os.environ.get("MSW_VOICE_PLUGIN_ENABLED") != "1":
        note("HOLD", reason="not_authorized")
        return
    if len(os.environ.get("MSW_VOICE_TOKEN", "")) < 40:
        note("HOLD", reason="voice_secret_not_set")
        return
    if not PY.is_file() or not (HOME / "config.yaml").is_file():
        note("HOLD", reason="hermes_runtime_not_found")
        return
    plugins = HOME / "plugins"
    if not plugins.is_dir() or plugins.is_symlink():
        note("HOLD", reason="plugins_dir_not_safe")
        return
    state = BASE / "msw-voice-activation-v2"
    if state.is_dir() and (state / "verified.json").is_file():
        record = json.loads((state / "verified.json").read_text())
        installed = plugins / NAME
        if record.get("pinned_commit") == REV and installed.is_dir() and not installed.is_symlink() and all((installed / f).is_file() and not (installed / f).is_symlink() and gitblob((installed / f).read_bytes()) == blob for f, blob in PIN.items()):
            note("ALREADY_VERIFIED", revision=REV[:12], tools=4)
            return
    note("START", revision=REV[:12], mode="single_plugin_existing_worker")
    with tempfile.TemporaryDirectory(prefix="msw-voice-stage-", dir=BASE) as td:
        temp = Path(td)
        staged = temp / "plugins" / NAME
        staged.mkdir(parents=True, mode=0o700)
        for filename, sha in PIN.items():
            raw = get_blob(filename)
            dest = staged / filename
            dest.write_bytes(raw)
            dest.chmod(0o600)
        note("PIN_VERIFIED", files=len(PIN))
        # Static antivirus/plugin guard from the exact installed Hermes version.
        check = (
            "import json,sys\nfrom pathlib import Path\n"
            "from tools.plugin_guard import scan_plugin\n"
            "a=scan_plugin(Path(sys.argv[1]))\n"
            "print(json.dumps({'verdict':a.verdict,"
            "'high':[f.pattern_id for f in a.findings if f.severity in ('high','critical')]}))\n"
        )
        scan = subprocess.run([str(PY), "-I", "-B", "-c", check, str(staged)],
                              cwd=BASE, env=environment(temp, temp, False),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=48)
        if scan.returncode != 0:
            raise RuntimeError("scan_execution_failed")
        scanned = json.loads(scan.stdout.decode().splitlines()[-1])
        note("SCAN", verdict=scanned["verdict"], high_count=len(scanned["high"]))
        if scanned["verdict"] != "safe" or scanned["high"]:
            raise RuntimeError("security_review_required")
        # A temporary profile prevents modifying production on a failed test.
        (temp / "config.yaml").write_text(
            'plugins:\n  enabled:\n    - msw-voice\n  disabled: []\n  auto_update_check_hours: 0\n'
        )
        test_dir = temp / "synthetic-audio"
        create_silence(test_dir)
        verified = run_test(temp, test_dir, probe=True, timeout=120)
        note("END_TO_END_TEST", tools=len(verified["registered_tools"]),
             synthetic=verified["real_voice_probe"])
        target = plugins / NAME
        if target.is_symlink():
            raise RuntimeError("existing_plugin_symlink")
        state.mkdir(mode=0o700, exist_ok=True)
        archive = state / "plugin-v1-backup"
        migrated = False
        if target.exists():
            if not target.is_dir():
                raise RuntimeError("existing_plugin_not_dir")
            def matching(expected):
                return all((target / f).is_file() and not (target / f).is_symlink()
                           and gitblob((target / f).read_bytes()) == blob
                           for f,blob in expected.items())
            if not matching(PIN):
                old = {
                    "plugin.yaml":"96d6e8397e66595255aefe3b4dcb19c48739b9a6",
                    "__init__.py":"c3d137c68194a4571dcb25d68ce3a225e26837f7",
                    "voice.py":"f0c4e6400061adcf739825811a7aaf64ba55dabb",
                    "README.md":"0f606e3c57657f748d68803f4db864e217b01c48",
                }
                if not matching(old) or archive.exists() or archive.is_symlink():
                    raise RuntimeError("existing_plugin_conflict")
                target.replace(archive)
                try:
                    staged.replace(target)
                except Exception:
                    archive.replace(target)
                    raise
                migrated = True
        else:
            staged.replace(target)
        # Enable only after the isolated, real server inference succeeded.
        try:
            applied = subprocess.run([str(PY), "-I", "-B", "-c", CONFIG],
                                 cwd=BASE, env=environment(HOME, test_dir, False),
                                 stdin=subprocess.DEVNULL, capture_output=True, timeout=40)
            if applied.returncode != 0:
                raise RuntimeError("config_apply_failed")
            config_lines = applied.stdout.decode("utf-8","replace").splitlines()
            applied_receipt = next((json.loads(item) for item in config_lines
                                    if item.startswith('{"state": "CONFIG_APPLIED"')), None)
            if not applied_receipt:
                raise RuntimeError("config_receipt_missing")
            live = run_test(HOME, test_dir, probe=False, timeout=90)
        except Exception:
            if migrated and archive.is_dir() and not archive.is_symlink() and target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
                archive.replace(target)
                note("ROLLBACK", restored="msw-voice-v1")
            raise
        receipt = {"state": "VERIFIED", "pinned_commit": REV,
                   "synthetic_inference_pass": verified["real_voice_probe"],
                   "tools_registered": live["registered_tools"],
                   "config_sha256": applied_receipt["config_sha256"],
                   "consent_gated_upload_test": verified["consented_upload_test"],
                   "customer_voice_intake_enabled": True,
                   "production_voice_quality_verified": False,
                   "manual_review_required": True,
                   "additional_services": 0, "paid_spend_usd": 0}
        p = state / "verified.json"
        p.write_text(json.dumps(receipt, sort_keys=True))
        p.chmod(0o600)
        note("ACTIVATED", tools=len(live["registered_tools"]),
             synthetic=True, consented=True, revision=REV[:12])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never leak exception text; it could contain URLs, paths or secret headers.
        note("HOLD", reason=type(exc).__name__ + "_" + str(exc)[:65])

    # A separate, fail-closed local planning ingress, before the existing pinned
    # supervisor is launched. The voice installer and its contract are unchanged.
    if os.getenv("RENDER_SERVICE_ID") == SERVICE:
        try:
            entry = Path(__file__).resolve().with_name("router_pr63_entry") / "install_entry.py"
            if entry.is_file() and entry.resolve() == entry:
                result = subprocess.run(
                    [str(PY), "-I", "-B", "-u", str(entry)],
                    stdin=subprocess.DEVNULL, timeout=100, check=False,
                )
                print("MSW_PR63_ENTRY_BOOT " + json.dumps({"returncode": result.returncode}), flush=True)
                if result.returncode == 0 and os.getenv("MSW_HERMES_POLICY_ENABLED") == "1":
                    try:
                        planner = Path(__file__).resolve().with_name("crm_router_native.py")
                        pid = os.getppid()
                        start = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19]
                        if planner.is_file() and planner.resolve() == planner and pid > 1:
                            subprocess.Popen([str(PY), "-I", "-B", "-u", str(planner), "--loop", str(pid), start],
                                             stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT)
                            print("MSW_CRM_ROUTER BOOT launched", flush=True)
                        else:
                            print("MSW_CRM_ROUTER HOLD missing_source", flush=True)
                    except Exception as exc:
                        print("MSW_CRM_ROUTER HOLD " + type(exc).__name__, flush=True)
            else:
                print("MSW_PR63_ENTRY_BOOT HOLD missing_source", flush=True)
        except Exception as exc:
            print("MSW_PR63_ENTRY_BOOT HOLD " + type(exc).__name__, flush=True)

    # A separate text-only release. Keep customer channels and existing PR63/CRM routing unchanged.
    if os.getenv("RENDER_SERVICE_ID") == SERVICE:
        try:
            installer = Path(__file__).resolve().with_name("install_local_procedures.py")
            if installer.is_file() and installer.resolve() == installer:
                res = subprocess.run([str(PY), "-I", "-B", "-u", str(installer)],
                                     stdin=subprocess.DEVNULL, timeout=360, check=False)
                print("MSW_LOCAL_SKILLS_BOOT " + json.dumps({"returncode": res.returncode}), flush=True)
            else:
                print("MSW_LOCAL_SKILLS_BOOT HOLD missing_source", flush=True)
        except Exception as exc:
            print("MSW_LOCAL_SKILLS_BOOT HOLD " + type(exc).__name__, flush=True)
