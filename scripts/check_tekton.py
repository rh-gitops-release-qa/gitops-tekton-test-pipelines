#!/usr/bin/env python3
"""Check that the pipelines, tasks and step actions in this repository fit together.

Tekton only finds these mistakes when a run starts, sometimes hours in. For every
reference to a file in this repository, the check makes sure that

  - the file exists and holds the expected kind,
  - every parameter passed is one the target declares,
  - every parameter the target requires (no default) is passed.

It also checks that each test-image script a task calls exists, and the syntax of the
scripts written inside the YAML.

Usage: scripts/check_tekton.py
"""
import pathlib
import re
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
THIS_REPO = "gitops-tekton-test-pipelines"
# URL parameters that point at this repository by default.
OWN_URL_PARAMS = re.compile(
    r"^\$\(params\.(CATALOG_TASK_URL|catalog-task-url|catalogTaskUrl|catalogUrl|taskGitUrl|taskUrl)\)$")
SCRIPT = re.compile(r"/usr/local/bin/((?:lib/)?[\w-]+\.(?:sh|py))")
SCRIPTS_DIR = ROOT / "test-image" / "scripts"

errors = []


def documents(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def params_of(entries):
    return {p["name"]: p.get("value") for p in entries or []}


def check_reference(where, ref, passed, kind):
    if not isinstance(ref, dict) or ref.get("resolver") != "git":
        return
    target = params_of(ref.get("params"))
    url, path = str(target.get("url", "")), target.get("pathInRepo")
    if not (OWN_URL_PARAMS.match(url) or THIS_REPO in url):
        if url.startswith("$("):
            errors.append(f"{where}: cannot tell which repository {url} is; "
                          "add it to OWN_URL_PARAMS if it is this one")
        return
    file = ROOT / str(path)
    if not file.is_file():
        errors.append(f"{where}: {path} does not exist")
        return
    doc = documents(file)[0]
    if doc.get("kind") != kind:
        errors.append(f"{where}: {path} is a {doc.get('kind')}, expected {kind}")
        return
    declared = {p["name"]: p for p in doc["spec"].get("params") or []}
    for name in passed:
        if name not in declared:
            errors.append(f"{where}: passes {name}, which {path} does not declare")
    for name, p in declared.items():
        if "default" not in p and name not in passed:
            errors.append(f"{where}: does not pass {name}, which {path} requires")


def check_script(where, step):
    """Syntax only. Tekton's $(...) references are valid shell as they stand."""
    script = step.get("script") or ""
    command = list(step.get("command") or []) + list(step.get("args") or [])
    if not script and command[:2] in (["/bin/bash", "-c"], ["/bin/sh", "-c"], ["bash", "-c"]):
        script = command[2]
    first = script.lstrip().split("\n", 1)[0]
    if first.startswith("#!") and "python" in first:
        try:
            compile(script, where, "exec")
        except SyntaxError as error:
            errors.append(f"{where}: {error}")
    elif script:
        result = subprocess.run(["bash", "-n"], input=script, capture_output=True, text=True)
        if result.returncode:
            errors.append(f"{where}: {result.stderr.strip()}")


def check_steps(where, spec):
    for step in (spec.get("steps") or []) + (spec.get("sidecars") or []):
        check_script(f"{where} step {step.get('name')}", step)
        check_reference(f"{where} step {step.get('name')}", step.get("ref"),
                        params_of(step.get("params")), "StepAction")


def check_pipeline(where, spec):
    for task in (spec.get("tasks") or []) + (spec.get("finally") or []):
        at = f"{where} task {task['name']}"
        passed = params_of(task.get("params"))
        matrix = task.get("matrix") or {}
        passed.update(params_of(matrix.get("params")))
        for combination in matrix.get("include") or []:
            passed.update(params_of(combination.get("params")))
        check_reference(at, task.get("taskRef"), passed, "Task")
        check_steps(at, task.get("taskSpec") or {})


def main():
    files = sorted(p for d in ("pipelines", "tasks", "stepactions", "examples")
                   for p in (ROOT / d).glob("*.yaml"))
    for path in files:
        where = str(path.relative_to(ROOT))
        for script in sorted(set(SCRIPT.findall(path.read_text()))):
            if not (SCRIPTS_DIR / script).is_file():
                errors.append(f"{where}: calls {script}, which is not in test-image/scripts")
        for doc in documents(path):
            spec, kind = doc.get("spec") or {}, doc.get("kind")
            if kind == "Pipeline":
                check_pipeline(where, spec)
            elif kind == "Task":
                check_steps(where, spec)
            elif kind == "StepAction":
                check_script(where, spec)
            elif kind == "PipelineRun":
                check_reference(where, spec.get("pipelineRef"),
                                params_of(spec.get("params")), "Pipeline")
    for error in errors:
        print(f"error: {error}")
    print(f"checked {len(files)} files, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
