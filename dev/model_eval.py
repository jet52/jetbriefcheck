#!/usr/bin/env python3
"""Compare jetbriefcheck's semantic checks on a local model against an Opus baseline.

The mechanical checks are deterministic Python and identical on any model; what
varies is the model's reading of the brief (the semantic checks) and, through
them, the recommendation. This harness runs the current skill on the same briefs
under Opus (the baseline, via `claude -p`) and under a local model (via `pi`,
the agent Omarchy's local-model launchers open), then lines the results up
check by check.

    python3 dev/model_eval.py list
    python3 dev/model_eval.py baseline                       # Opus, default briefs (cached)
    python3 dev/model_eval.py run inkling-2-mini-gufo        # whole skill in pi, then compare
    python3 dev/model_eval.py run qwen3.8-27b-gufo --mode semantic
    python3 dev/model_eval.py run claude:sonnet              # a Claude model, same comparison
    python3 dev/model_eval.py compare test-data/model-eval/runs/<run>

Briefs: by default the patterns listed in test-data/model-eval/briefs.txt (one
per line, matched against test-data/*.pdf filenames; # comments allowed). The
list lives in gitignored test-data/ because the filenames carry docket numbers,
which the pre-push check rightly refuses. Pass patterns or PDF paths to pick
others, or --all for every filed brief in test-data/.

Modes for `run`:
  full      pi follows SKILL.md end to end on the PDF, as a user's run would.
  semantic  the harness supplies the Phase 1 intermediate JSON and pi does only
            Phase 2 (read + write tools, no shell). Separates agent-loop
            failures from reading failures.

Both sides run without MCP servers, so citation grounding (Phase 2C) is skipped
the way the skill skips it when ndlaw is absent; it is advisory and outside the
comparison. Recommendations are recomputed by the harness from each side's
semantic JSON against one shared intermediate JSON, so mechanical results are
held constant and any difference in recommendation comes from the semantic checks.

Everything is written under test-data/model-eval/ (gitignored).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skill"
TEST_DATA = REPO / "test-data"
EVAL = TEST_DATA / "model-eval"
BRIEFS_FILE = EVAL / "briefs.txt"
BASELINE = EVAL / "baseline"
REFERENCE = EVAL / "reference"
RUNS = EVAL / "runs"
VENV_PY = REPO / ".venv" / "bin" / "python"

BASELINE_MODEL = "opus"
NO_MCP = '{"mcpServers": {}}'


# ---------------------------------------------------------------- briefs

def filed_briefs() -> list[Path]:
    """Every filed brief in test-data: not a generated report, not a synthetic fixture."""
    return sorted(
        p for p in TEST_DATA.glob("*.pdf")
        if not p.name.startswith(("compliance-", "hidden-text-"))
    )


def resolve_brief(token: str) -> Path:
    path = Path(token).expanduser()
    if path.suffix.lower() == ".pdf" and path.is_file():
        return path.resolve()
    hits = [p for p in filed_briefs() if token.lower() in p.name.lower()]
    exact = [p for p in hits if p.stem.lower() == token.lower()]
    if exact:
        return exact[0]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        sys.exit(f"No brief in {TEST_DATA} matches {token!r}.")
    sys.exit(f"{token!r} matches {len(hits)} briefs; be more specific:\n  "
             + "\n  ".join(p.name for p in hits))


def default_patterns() -> list[str]:
    if not BRIEFS_FILE.is_file():
        sys.exit(f"No default brief list at {BRIEFS_FILE}. Create it (one filename "
                 "pattern per line), or name briefs on the command line, or pass --all.")
    lines = (ln.split("#", 1)[0].strip() for ln in BRIEFS_FILE.read_text().splitlines())
    return [ln for ln in lines if ln]


def select_briefs(args) -> list[Path]:
    if args.all:
        return filed_briefs()
    return [resolve_brief(t) for t in (args.briefs or default_patterns())]


def safe_name(pdf: Path) -> str:
    """Filename the agents see: no spaces or shell metacharacters."""
    return re.sub(r"[^\w.-]+", "_", pdf.name)


def stem_of(pdf: Path) -> str:
    return Path(safe_name(pdf)).stem


# ---------------------------------------------------------------- helpers

def python_for_skill() -> str:
    return str(VENV_PY) if VENV_PY.exists() else sys.executable


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", "skill"],
                               capture_output=True, text=True).stdout.strip()
        return out + ("+dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def skill_version() -> str:
    try:
        return json.loads((SKILL / "version.json").read_text()).get("version", "?")
    except (OSError, ValueError):
        return "?"


def fmt_secs(s: float | None) -> str:
    if s is None:
        return "-"
    m, s = divmod(int(s), 60)
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m{s:02d}s"


def run_agent(cmd: list[str], cwd: Path, log: Path, timeout_min: float,
              env: dict | None = None) -> dict:
    """Run an agent to completion (or timeout), logging stdout+stderr. Returns timing facts."""
    started = time.time()
    timed_out = False
    with log.open("w") as fh:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env, start_new_session=True)
        try:
            proc.wait(timeout=timeout_min * 60)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        except KeyboardInterrupt:
            os.killpg(proc.pid, signal.SIGTERM)
            raise
    return {"exit_code": proc.returncode, "timed_out": timed_out,
            "seconds": round(time.time() - started, 1)}


def prepare_workdir(pdf: Path, workdir: Path, force: bool) -> Path:
    if workdir.exists():
        if not force:
            return workdir / safe_name(pdf)
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)
    shutil.copy2(pdf, workdir / safe_name(pdf))
    return workdir / safe_name(pdf)


def skill_prompt(pdf_name: str, workdir: Path) -> str:
    return (
        f"Run the jetbriefcheck skill on the brief {pdf_name}, which is already saved in the "
        f"current directory ({workdir}). The skill's directory is {SKILL} (also in "
        f"$CLAUDE_SKILL_DIR): read {SKILL}/SKILL.md and follow it. This is an unattended "
        "evaluation run. Nobody can answer questions, so never wait for input; where the skill "
        "says to ask the user, follow its instructions for when asking is unavailable. "
        "Write every output file in the current directory."
    )


def semantic_prompt(intermediate: Path, out: Path) -> str:
    return (
        f"Carry out one step of the jetbriefcheck skill: Phase 2, the semantic analysis. "
        f"Read {SKILL}/workflows/appellate.md; Phase 2 says which other parts of it and of {SKILL}/references "
        f"to read. The Phase 1 output already exists at {intermediate}. Read it, evaluate every "
        f"semantic check as Phase 2 directs, and write the results to {out} in the schema Phase 2 "
        "gives. Do not run any scripts, and do not read any *-hiddentext.json file. This is an "
        "unattended run: nobody can answer questions, so never wait for input."
    )


def on_ac_power() -> bool | None:
    """True on mains power, False on battery, None if the machine doesn't say.
    Local-model speed depends on it (the GPU clocks down on battery)."""
    for supply in Path("/sys/class/power_supply").glob("*"):
        try:
            if (supply / "type").read_text().strip() == "Mains":
                return (supply / "online").read_text().strip() == "1"
        except OSError:
            continue
    return None


CLAUDE_FULL_TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "Skill"]
CLAUDE_SEMANTIC_TOOLS = ["Read", "Write"]


def claude_cmd(model: str, prompt: str, tools: list[str]) -> list[str]:
    """claude -p with no MCP servers, so both sides skip citation grounding alike."""
    return ["claude", "-p", "--model", model, "--output-format", "json",
            "--permission-mode", "acceptEdits",
            "--tools", ",".join(tools), "--allowedTools", *tools,
            "--add-dir", str(SKILL),
            "--strict-mcp-config", "--mcp-config", NO_MCP,
            "--", prompt]


def claude_env() -> dict:
    env = agent_env()
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    return env


def claude_result(log: Path) -> dict:
    """From claude --output-format json: the resolved model id, turns, usage."""
    try:
        result = json.loads(log.read_text())
    except (OSError, ValueError):
        return {}
    return {"claude": {k: result.get(k) for k in
                       ("num_turns", "total_cost_usd", "usage", "modelUsage", "is_error")}}


def agent_env() -> dict:
    env = dict(os.environ)
    env["CLAUDE_SKILL_DIR"] = str(SKILL)
    return env


# ---------------------------------------------------------------- reference intermediate

def reference_intermediate(pdf: Path) -> Path:
    """Phase 1 output for this brief, generated once and shared by every comparison."""
    stem = stem_of(pdf)
    out_dir = REFERENCE / stem
    path = out_dir / f"{stem}-intermediate.json"
    if path.exists():
        return path
    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / safe_name(pdf)
    shutil.copy2(pdf, src)
    res = subprocess.run([python_for_skill(), str(SKILL / "scripts" / "check_brief.py"),
                          str(src), "--output-dir", str(out_dir), "--skip-version-check"],
                         capture_output=True, text=True)
    if res.returncode != 0 or not path.exists():
        sys.exit(f"check_brief.py failed on {pdf.name}:\n{res.stderr[-2000:]}")
    return path


def recompute_recommendation(intermediate: Path, semantic: Path, out_dir: Path) -> dict | None:
    out_dir.mkdir(parents=True, exist_ok=True)
    res = subprocess.run([python_for_skill(), str(SKILL / "scripts" / "build_report.py"),
                          "--intermediate", str(intermediate), "--semantic", str(semantic),
                          "--output-dir", str(out_dir), "--model", "model-eval recompute"],
                         capture_output=True, text=True)
    if res.returncode != 0:
        return {"error": res.stderr.strip()[-500:]}
    text = res.stdout
    start = text.find("{")
    try:
        return json.loads(text[start:]) if start >= 0 else None
    except ValueError:
        return {"error": "unparseable build_report.py output"}


# ---------------------------------------------------------------- baseline

def cmd_baseline(args) -> None:
    briefs = select_briefs(args)
    if not shutil.which("claude"):
        sys.exit("claude CLI not found on PATH.")
    print(f"Opus baseline for {len(briefs)} brief(s) -> {BASELINE}")
    for i, pdf in enumerate(briefs, 1):
        stem = stem_of(pdf)
        workdir = BASELINE / stem
        semantic = workdir / f"{stem}-semantic.json"
        if semantic.exists() and not args.force:
            print(f"[{i}/{len(briefs)}] {stem}: cached")
            continue
        local_pdf = prepare_workdir(pdf, workdir, force=True)
        reference_intermediate(pdf)
        print(f"[{i}/{len(briefs)}] {stem}: running Opus (log: {workdir / 'agent.log'})", flush=True)
        cmd = claude_cmd(BASELINE_MODEL, skill_prompt(local_pdf.name, workdir), CLAUDE_FULL_TOOLS)
        facts = run_agent(cmd, workdir, workdir / "agent.log", args.timeout, claude_env())
        meta = {"agent": "claude", "model": BASELINE_MODEL, "mode": "full", "pdf": str(pdf),
                "skill_version": skill_version(), "commit": git_commit(),
                "finished": dt.datetime.now().isoformat(timespec="seconds"), **facts,
                **claude_result(workdir / "agent.log")}
        (workdir / "meta.json").write_text(json.dumps(meta, indent=2))
        ok = "ok" if semantic.exists() else "NO semantic.json"
        print(f"    {ok} in {fmt_secs(facts['seconds'])}"
              + (" (TIMED OUT)" if facts["timed_out"] else ""))


# ---------------------------------------------------------------- local run

def models_status() -> dict:
    res = subprocess.run(["omarchy-models", "status", "--json"], capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f"omarchy-models status failed: {res.stderr.strip()}")
    return json.loads(res.stdout)


def ensure_model(recipe: str, make_room: bool) -> None:
    models = models_status().get("models", {})
    if recipe not in models:
        sys.exit(f"No local model {recipe!r}. Set up here: {', '.join(models) or 'none'}")
    m = models[recipe]
    if (m.get("unit"), m.get("sub_state")) == ("active", "running"):
        return
    print(f"Starting {recipe} ...", flush=True)
    cmd = ["omarchy-models", "start", recipe] + (["--make-room"] if make_room else [])
    if subprocess.run(cmd).returncode != 0:
        sys.exit(f"Could not start {recipe}. If it lacks memory, close other apps, "
                 "or pass --make-room to stop other running models.")
    for _ in range(120):
        m = models_status()["models"][recipe]
        if (m.get("unit"), m.get("sub_state")) == ("active", "running"):
            return
        time.sleep(5)
    sys.exit(f"{recipe} did not reach running state in 10 minutes.")


def pi_overlay(recipe: str) -> list[str]:
    res = subprocess.run(["omarchy-models", "overlay", "pi", recipe], capture_output=True, text=True)
    lines = res.stdout.strip().splitlines()
    if res.returncode != 0 or len(lines) != 3:
        sys.exit(f"omarchy-models overlay pi {recipe} failed: {res.stderr.strip() or res.stdout}")
    path, provider, model = lines
    return ["--extension", path, "--provider", provider, "--model", model]


def cmd_run(args) -> None:
    briefs = select_briefs(args)
    claude_model = args.recipe.split(":", 1)[1] if args.recipe.startswith("claude:") else None
    if claude_model is None and not shutil.which("pi"):
        sys.exit("pi not found on PATH.")
    if claude_model is not None and not shutil.which("claude"):
        sys.exit("claude CLI not found on PATH.")
    missing = [stem_of(p) for p in briefs
               if not (BASELINE / stem_of(p) / f"{stem_of(p)}-semantic.json").exists()]
    if missing:
        print("No Opus baseline yet for: " + ", ".join(missing)
              + "\n  (run `python3 dev/model_eval.py baseline` with the same briefs; "
                "the comparison will list these as missing)")
    if claude_model is None:
        ensure_model(args.recipe, args.make_room)
        overlay = pi_overlay(args.recipe)

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    run_dir = RUNS / f"{args.recipe.replace(':', '-')}-{args.mode}-{stamp}"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({
        "recipe": args.recipe, "mode": args.mode, "thinking": args.thinking,
        "skill_version": skill_version(), "commit": git_commit(),
        "briefs": [str(p) for p in briefs], "started": stamp}, indent=2))
    print(f"{args.recipe} ({args.mode} mode) on {len(briefs)} brief(s) -> {run_dir}")

    for i, pdf in enumerate(briefs, 1):
        stem = stem_of(pdf)
        workdir = run_dir / stem
        local_pdf = prepare_workdir(pdf, workdir, force=True)
        inter = reference_intermediate(pdf)
        if args.mode == "semantic":
            local_pdf.unlink()  # nothing to read but the intermediate
            local_inter = workdir / inter.name
            shutil.copy2(inter, local_inter)
            prompt = semantic_prompt(local_inter, workdir / f"{stem}-semantic.json")
        else:
            prompt = skill_prompt(local_pdf.name, workdir)
        if claude_model is not None:
            tools = CLAUDE_SEMANTIC_TOOLS if args.mode == "semantic" else CLAUDE_FULL_TOOLS
            cmd, env = claude_cmd(claude_model, prompt, tools), claude_env()
        else:
            cmd = ["pi", "-p", *overlay, "--no-mcp", "--no-context-files", "--no-skills",
                   "--no-prompt-templates", "--session-dir", str(workdir / ".pi-sessions")]
            if args.thinking:
                cmd += ["--thinking", args.thinking]
            if args.mode == "semantic":
                cmd += ["--tools", "read,write"]
            cmd, env = cmd + [prompt], agent_env()
        print(f"[{i}/{len(briefs)}] {stem}: running (log: {workdir / 'agent.log'})", flush=True)
        ac_start = on_ac_power()
        facts = run_agent(cmd, workdir, workdir / "agent.log", args.timeout, env)
        meta = {"agent": "claude" if claude_model else "pi", "model": args.recipe,
                "mode": args.mode, "pdf": str(pdf),
                "on_ac": ac_start if ac_start == on_ac_power() else None,  # None: changed mid-run
                "finished": dt.datetime.now().isoformat(timespec="seconds"), **facts}
        if claude_model:
            meta.update(claude_result(workdir / "agent.log"))
        (workdir / "meta.json").write_text(json.dumps(meta, indent=2))
        ok = "ok" if (workdir / f"{stem}-semantic.json").exists() else "NO semantic.json"
        print(f"    {ok} in {fmt_secs(facts['seconds'])}"
              + (" (TIMED OUT)" if facts["timed_out"] else ""), flush=True)

    print()
    compare_run(run_dir)
    if claude_model is None:
        print(f"\nThe model is still running; stop it with: omarchy models stop {args.recipe}")


# ---------------------------------------------------------------- comparison

def status(r: dict | None) -> str:
    if r is None:
        return "omitted"
    if not r.get("applicable", True):
        return "n/a" if r.get("passed") else "undetermined"
    return "pass" if r.get("passed") else "fail"


def load_semantic(path: Path) -> tuple[dict[str, dict] | None, str | None]:
    if not path.exists():
        return None, "no semantic.json produced"
    try:
        data = json.loads(path.read_text())
        rows = data["semantic_results"] if isinstance(data, dict) else data
        return {r["check_id"]: r for r in rows if isinstance(r, dict) and "check_id" in r}, None
    except (ValueError, KeyError, TypeError) as e:
        return None, f"semantic.json unreadable: {e}"


def known_check_ids() -> list[str]:
    sys.path.insert(0, str(SKILL))
    try:
        from core.semantic_definitions import SEMANTIC_CHECKS
        return [c[0] for c in SEMANTIC_CHECKS]
    except Exception:
        return []
    finally:
        sys.path.remove(str(SKILL))


def compare_results(base: dict[str, dict], cand: dict[str, dict],
                    check_ids: list[str]) -> dict:
    """Line up two semantic result sets. A 'missed' check is the dangerous direction:
    the baseline found a failure the candidate passed."""
    ids = list(check_ids) + sorted((set(base) | set(cand)) - set(check_ids))
    rows, counts = [], {"agree": 0, "missed": 0, "extra": 0, "other": 0}
    for cid in ids:
        b, c = base.get(cid), cand.get(cid)
        bs, cs = status(b), status(c)
        if bs == cs:
            counts["agree"] += 1
            continue
        if bs == "fail" and cs == "pass":
            kind = "missed"
        elif bs == "pass" and cs == "fail":
            kind = "extra"
        else:
            kind = "other"
        counts[kind] += 1
        ref = b or c or {}
        rows.append({"check_id": cid, "name": ref.get("name", ""), "kind": kind,
                     "severity": (b or {}).get("severity") or (c or {}).get("severity", ""),
                     "baseline": bs, "candidate": cs,
                     "baseline_msg": (b or {}).get("message", ""),
                     "candidate_msg": (c or {}).get("message", "")})
    return {"total": len(ids), "counts": counts, "rows": rows}


def clip(s: str, n: int = 180) -> str:
    s = " ".join((s or "").split()).replace("|", "\\|")
    return s if len(s) <= n else s[: n - 1] + "…"


def compare_run(run_dir: Path) -> None:
    run_dir = run_dir.resolve()
    info = json.loads((run_dir / "run.json").read_text()) if (run_dir / "run.json").exists() else {}
    check_ids = known_check_ids()
    briefs = sorted(d for d in run_dir.iterdir() if d.is_dir())
    summary, sections = [], []

    for wd in briefs:
        stem = wd.name
        meta = json.loads((wd / "meta.json").read_text()) if (wd / "meta.json").exists() else {}
        base, berr = load_semantic(BASELINE / stem / f"{stem}-semantic.json")
        cand, cerr = load_semantic(wd / f"{stem}-semantic.json")
        inter = REFERENCE / stem / f"{stem}-intermediate.json"
        rec_b = rec_c = None
        if inter.exists():
            if base is not None:
                rec_b = recompute_recommendation(inter, BASELINE / stem / f"{stem}-semantic.json",
                                                 BASELINE / stem / "recomputed")
            if cand is not None:
                rec_c = recompute_recommendation(inter, wd / f"{stem}-semantic.json",
                                                 wd / "recomputed")
        rb = (rec_b or {}).get("recommendation", "-")
        rc = (rec_c or {}).get("recommendation", "-")
        entry = {"brief": stem, "seconds": meta.get("seconds"), "timed_out": meta.get("timed_out"),
                 "on_ac": meta.get("on_ac", "unrecorded"),
                 "baseline_rec": rb, "candidate_rec": rc}
        if base is None or cand is None:
            entry["error"] = "baseline: " + berr if base is None else "candidate: " + cerr
            summary.append(entry)
            sections.append(f"## {stem}\n\n**Not compared** — {entry['error']}.\n")
            continue
        cmp = compare_results(base, cand, check_ids)
        entry.update(cmp["counts"], total=cmp["total"])
        summary.append(entry)

        lines = [f"## {stem}", "",
                 f"Recommendation: Opus **{rb}**, model **{rc}**"
                 + ("" if rb == rc else "  ← differs") + "  ",
                 f"Agreement {cmp['counts']['agree']}/{cmp['total']}; missed failures "
                 f"{cmp['counts']['missed']}; extra failures {cmp['counts']['extra']}; "
                 f"other {cmp['counts']['other']}. Time {fmt_secs(meta.get('seconds'))}"
                 + (" (timed out)" if meta.get("timed_out") else "") + ".", ""]
        if cmp["rows"]:
            lines += ["| Check | Kind | Sev. | Opus | Model | Opus says | Model says |",
                      "|---|---|---|---|---|---|---|"]
            order = {"missed": 0, "extra": 1, "other": 2}
            for r in sorted(cmp["rows"], key=lambda r: order[r["kind"]]):
                lines.append(f"| {r['check_id']} {clip(r['name'], 40)} | {r['kind']} | "
                             f"{r['severity']} | {r['baseline']} | {r['candidate']} | "
                             f"{clip(r['baseline_msg'])} | {clip(r['candidate_msg'])} |")
            lines.append("")
        sections.append("\n".join(lines))

    head = [f"# {info.get('recipe', run_dir.name)} vs Opus — {info.get('mode', '?')} mode", "",
            f"Run `{run_dir.name}`; skill {info.get('skill_version', '?')} "
            f"({info.get('commit', '?')}). Opus baselines in `{BASELINE}`.", "",
            "*Missed* = Opus failed the check and the model under test passed it (the dangerous "
            "direction). *Extra* = the reverse. *Other* = applicability disagreements or "
            "omitted checks. Opus is the reference here, not ground truth: read the "
            "disagreements before scoring them.", "",
            "| Brief | Rec. Opus | Rec. model | Agree | Missed | Extra | Other | Time |",
            "|---|---|---|---|---|---|---|---|"]
    for e in summary:
        if "error" in e:
            head.append(f"| {e['brief']} | {e['baseline_rec']} | {e['candidate_rec']} | "
                        f"— | — | — | — | {fmt_secs(e['seconds'])} |")
        else:
            head.append(f"| {e['brief']} | {e['baseline_rec']} | {e['candidate_rec']} | "
                        f"{e['agree']}/{e['total']} | {e['missed']} | {e['extra']} | "
                        f"{e['other']} | {fmt_secs(e['seconds'])}"
                        + (" ⏱" if e.get("timed_out") else "")
                        + {False: " (battery)", None: " (power changed)"}.get(e.get("on_ac"), "")
                        + " |")
    report = "\n".join(head) + "\n\n" + "\n".join(sections)
    (run_dir / "comparison.md").write_text(report)
    (run_dir / "comparison.json").write_text(json.dumps(summary, indent=2))
    print(report)
    print(f"Written: {run_dir / 'comparison.md'}")


def cmd_compare(args) -> None:
    run_dir = Path(args.run_dir)
    if not run_dir.is_dir():
        run_dir = RUNS / args.run_dir
    if not run_dir.is_dir():
        sys.exit(f"No run directory {args.run_dir!r}.")
    compare_run(run_dir)


# ---------------------------------------------------------------- list

def cmd_list(args) -> None:
    print(f"Default briefs ({BRIEFS_FILE.relative_to(REPO)}):")
    try:
        for p in [resolve_brief(t) for t in default_patterns()]:
            print(f"  {stem_of(p)}")
    except SystemExit as e:
        print(f"  {e}")
    print(f"\nFiled briefs in test-data (--all), baseline cached = *:")
    for p in filed_briefs():
        mark = "*" if (BASELINE / stem_of(p) / f"{stem_of(p)}-semantic.json").exists() else " "
        print(f"  {mark} {p.name}")
    print("\nLocal models:")
    try:
        for rid, m in models_status().get("models", {}).items():
            state = f"{m.get('unit')}/{m.get('sub_state')}"
            fit = "" if m.get("fits") else f"  (now: {m.get('fit_reason')})"
            print(f"  {rid:28} ctx {m.get('ctx')}  {state}{fit}")
    except (SystemExit, OSError) as e:
        print(f"  unavailable: {e}")
    if RUNS.is_dir():
        print("\nRuns:")
        for d in sorted(RUNS.iterdir()):
            print(f"  {d.name}" + ("" if (d / "comparison.md").exists() else "  (no comparison)"))


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def brief_args(p):
        p.add_argument("briefs", nargs="*", help="filename patterns or PDF paths (default: briefs.txt)")
        p.add_argument("--all", action="store_true", help="every filed brief in test-data/")

    p = sub.add_parser("baseline", help="run the skill under Opus via claude -p (cached)")
    brief_args(p)
    p.add_argument("--force", action="store_true", help="re-run even if cached")
    p.add_argument("--timeout", type=float, default=45, help="minutes per brief (default 45)")
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser("run", help="run the skill on a local model via pi, then compare")
    p.add_argument("recipe", help="omarchy local model (e.g. inkling-2-mini-gufo), "
                   "or claude:<model> (e.g. claude:sonnet) to run Claude Code headless")
    brief_args(p)
    p.add_argument("--mode", choices=("full", "semantic"), default="full")
    p.add_argument("--thinking", choices=("off", "minimal", "low", "medium", "high", "xhigh", "max"),
                   help="pi thinking level (default: pi's own)")
    p.add_argument("--timeout", type=float, default=120, help="minutes per brief (default 120)")
    p.add_argument("--make-room", action="store_true",
                   help="let omarchy-models stop other running models to fit this one")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("compare", help="(re)write the comparison for a run")
    p.add_argument("run_dir", help="run directory, or its name under test-data/model-eval/runs/")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("list", help="show briefs, cached baselines, local models, runs")
    p.set_defaults(func=cmd_list)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
