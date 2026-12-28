"""Summarize only the public benchmark run; never publish guest data or credentials."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

from harbor.models.trial.result import TrialResult


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summary(text, length=1600):
    text = re.sub(r"https?://[^ ]+", "[URL]", text)
    text = re.sub(r"\S+@\S+", "[address]", text)
    text = re.sub(r"(?i)(password|secret|token|authorization|private key)[^\n]*", "[filtered]", text)
    return text[-length:].replace("::", ": :")


def watch():
    seen = set()
    done = set()
    while True:
        for trial in sorted(Path("jobs/kvm").glob("*/result.json")):
            if trial not in done:
                try:
                    v = TrialResult.model_validate_json(trial.read_bytes())
                except (ValueError, OSError):
                    continue
                print("Trial", v.task_name, v.reward_valid, v.verifier_result and v.verifier_result.rewards,
                      v.exception_info and v.exception_info.exception_type, flush=True)
                done.add(trial)
        # Only inspect this ephemeral runner's benchmark controllers.
        for line in subprocess.check_output(["docker","ps","-a","--format","{{.ID}} {{.Names}}"],text=True).splitlines():
            cid, name = line.split()
            if "main" not in name or cid in seen:
                continue
            if subprocess.run(["docker","exec",cid,"test","-f","/run/os-omni.ready"],capture_output=True).returncode == 0:
                print("Boot OK", name, flush=True)
                seen.add(cid)
            elif "Traceback" in (logs:=subprocess.run(["docker","logs","--tail","18",cid],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).stdout):
                print("Boot failed", name, summary(logs), flush=True)
                seen.add(cid)
        threading.Event().wait(12)


def report():
    folder = Path("jobs/kvm")
    generated = json.loads(Path("datasets/os-omni/generation_report.json").read_text())
    tasks = {r["directory"] for r in generated["tasks"]}
    profile = os.environ["OMNI_PROFILE"]
    assert len(tasks) == {"smoke":2, "delta":1, "full":48}[profile]
    disk = Path(os.environ["RUNNER_TEMP"])/"omni/linux.qcow2.sha256"
    out = Path("evidence")
    out.mkdir(exist_ok=True)
    trials = []
    for p in sorted(folder.glob("*/result.json")):
        v = TrialResult.model_validate_json(p.read_bytes())
        d = p.parent
        name = Path(v.config.task.path).name
        assert name in tasks
        ev = d/"verifier/evaluation.json"
        verdict = json.loads(ev.read_text()) if ev.is_file() else {}
        exc = v.exception_info
        score = (v.verifier_result.rewards or {}).get("reward") if v.verifier_result else None
        trials.append(dict(task=name, trial=v.trial_name, checksum=v.task_checksum,
                           agent=v.agent_info.name, valid=v.reward_valid,
                           score=score, status=verdict.get("status"),
                           error=exc.exception_type if exc else None,
                           start=v.started_at, end=v.finished_at, result_sha256=sha(p),
                           evaluation_sha256=sha(ev) if ev.exists() else None))
        if not v.reward_valid or score != 1 or exc or verdict.get("status") != "PASS":
            print("Problem:", name, summary(str(exc.exception_message) if exc else str(verdict.get("message"))))
            for log in ["agent/oracle.txt","verifier/error.txt","verifier/test-stderr.txt","trial.log"]:
                path=d/log
                if path.is_file():
                    print(log, summary(path.read_text(errors="replace")))
    raw = folder/"result.json"
    job = json.loads(raw.read_text()) if raw.is_file() else {}
    stats = job.get("stats", {})
    summary_data = dict(
        adapter_revision=os.environ["ADAPTER_SHA"],
        package_tree=subprocess.check_output(["git","rev-parse","HEAD:src/os-omni/src/os_omni"],text=True).strip(),
        upstream_revision=generated["upstream_revision"], profile=profile,
        harbor=os.environ["HARBOR_VERSION"], accelerator="kvm",
        disk_sha256=disk.read_text().split()[0], run_id=os.environ["GITHUB_RUN_ID"],
        run_attempt=os.environ["GITHUB_RUN_ATTEMPT"], workflow_commit=os.environ["GITHUB_SHA"],
        job_sha256=sha(raw) if raw.is_file() else None, trials=sorted(trials,key=lambda t:t["task"]))
    (out/"trials.json").write_text(json.dumps(summary_data,indent=2,default=str)+"\n")
    if raw.is_file() and not re.search(r'(?i)(token|password|://|/home/|@[a-z0-9-]+\.|secret)', raw.read_text()):
        (out/"job.json").write_bytes(raw.read_bytes())
    print("Harbor counts:", {k:v for k,v in stats.items() if k.startswith("n_")})
    print("Total",len(trials),"valid full credits",sum(r["score"]==1 and r["valid"] for r in trials))
    assert {t["task"] for t in trials}==tasks and len(trials)==len(tasks)
    assert stats["n_completed_trials"]==len(tasks) and stats["n_errored_trials"]==stats["n_retries"]==0
    assert all(t["agent"]=="oracle" and t["valid"] and t["score"]==1 and t["status"]=="PASS" and not t["error"] for t in trials)


if __name__ == "__main__":
    watch() if sys.argv[1]=="watch" else report()
