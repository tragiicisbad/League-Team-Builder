"""Append a development milestone on the isolated public reporting branch."""
import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schema.json").read_text())
FIELDS = SCHEMA["properties"]
REPO = "tragiicisbad/League-Team-Builder"
REF = "devhub-reports-v1"
ANCHOR = "01011f20f3c64b52320b9040924c76b5a7bebccc"
TEAM = {"70xrightt": 342302315, "tragiicisbad": 116868948, "cxal-dev": 368627672}
UNSAFE = re.compile(r"[<>\x00-\x1f\u202a-\u202e\u2066-\u2069]|gh[pousr]_|github_pat_|-----BEGIN|://\S+@|(?:token|password|secret|api.key)\s*[:=]", re.I)


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def validate(data):
    if (not isinstance(data, dict) or not set(SCHEMA["required"]) <= data.keys() <= FIELDS.keys()
            or (data.get("event") == "pr" or data.get("percent") == 90) and "pr" not in data):
        raise ValueError("Missing or unsupported fields")
    for key, value in data.items():
        rules = FIELDS[key]
        if "const" in rules or "enum" in rules:
            options = rules.get("enum", [rules.get("const")])
            valid = type(value) is type(options[0]) and value in options
        elif rules["type"] == "integer":
            valid = type(value) is int and rules["minimum"] <= value <= rules["maximum"]
        else:
            valid = (isinstance(value, str) and value.strip() and len(value) <= rules["maxLength"]
                     and not UNSAFE.search(value) and re.fullmatch(rules.get("pattern", ".+"), value))
        if not valid:
            raise ValueError("Invalid or sensitive field " + key)
    datetime.strptime(data["at"], "%Y-%m-%dT%H:%M:%SZ")
    if len(encode(data)) > 4096:
        raise ValueError("Report exceeds 4096 bytes")
    return data


def gh(endpoint, payload=None):
    args = ["gh", "api", "--hostname", "github.com", endpoint]
    if payload:
        args += ["--input", "-"]
    return json.loads(subprocess.check_output(args, input=encode(payload) if payload else None, timeout=30))


def identity():
    user = gh("user")
    login = user["login"]
    if TEAM.get(login) != user["id"] or not gh(f"repos/{REPO}")["permissions"]["push"]:
        raise ValueError("Approved GitHub account with repository write access required")
    return login


def publish(data):
    validate(data)
    if identity() != data["developer"]:
        raise ValueError("GitHub account mismatch")
    path = f"team/devhub/updates/{data['id']}.json"
    raw = encode(data)
    query = """mutation($input:CreateCommitOnBranchInput!){
      createCommitOnBranch(input:$input){commit{oid signature{isValid}}}}"""
    for attempt in range(4):
        head = gh(f"repos/{REPO}/git/ref/heads/{REF}")["object"]["sha"]
        change = {"branch": {"repositoryNameWithOwner": REPO, "branchName": REF},
                  "expectedHeadOid": head,
                  "message": {"headline": "DevHub v1 " + data["claim"], "body": raw.decode()},
                  "fileChanges": {"additions": [{"path": path, "contents": base64.b64encode(raw).decode()}]}}
        try:
            result = gh("graphql", {"query": query, "variables": {"input": change}})
            commit = result["data"]["createCommitOnBranch"]["commit"]
            if not (commit["signature"] or {}).get("isValid"):
                raise ValueError("Unverified commit. Review before retrying.")
            return commit["oid"]
        except subprocess.CalledProcessError:
            if attempt == 3 or gh(f"repos/{REPO}/git/ref/heads/{REF}")["object"]["sha"] == head:
                raise
            time.sleep(0.5 * (attempt + 1))


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def verified_report(commit):
    """Match the Site trust boundary before displaying or counting a report."""
    metadata = commit["commit"]
    if (not metadata["verification"]["verified"] or len(commit["parents"]) != 1
            or (commit.get("committer") or {}).get("id") != 19864447):
        raise ValueError("Missing GitHub signature or invalid parent count")
    title, _, body = metadata["message"].partition("\n\n")
    data = validate(json.loads(body))
    author = commit.get("author") or {}
    if (title != "DevHub v1 " + data["claim"] or author.get("login") != data["developer"]
            or author.get("id") != TEAM[data["developer"]]):
        raise ValueError("Report claim or GitHub author mismatch")
    return data


def audit_remote():
    """Pin one tip, walk the signed chain to its anchor and verify each file."""
    sha = gh(f"repos/{REPO}/git/ref/heads/{REF}")["object"]["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid reporting reference")
    git("fetch", "--quiet", "--no-tags", "origin", f"refs/heads/{REF}")
    seen, authors, sessions = set(), set(), {}
    while sha != ANCHOR:
        page = gh(f"repos/{REPO}/commits?sha={sha}&per_page=100")
        if not page:
            raise ValueError("Missing report ancestry")
        for commit in page:
            if sha != commit["sha"]:
                raise ValueError("Discontinuous report ancestry")
            data = verified_report(commit)
            if data["id"] in seen:
                raise ValueError("Duplicate event ID")
            path = "team/devhub/updates/" + data["id"] + ".json"
            if subprocess.check_output(["git", "show", sha + ":" + path]) != encode(data):
                raise ValueError("Signed body and file differ at " + sha)
            seen.add(data["id"])
            authors.add(data["developer"])
            if data["event"] in ("blocked", "unblock"):
                key = (data["claim"], data["developer"], data["session"])
                sessions.setdefault(key, data["event"])
            sha = commit["parents"][0]["sha"]
            if sha == ANCHOR:
                break
    print("Verified", len(seen), "signed reports from", ", ".join(sorted(authors)))
    print("Blocked sessions", sum(v == "blocked" for v in sessions.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["identify", "validate", *FIELDS["event"]["enum"]])
    parser.add_argument("--remote", action="store_true", help="Also verify the signed GitHub history")
    parser.add_argument("--project", dest="claim", help="Shared claim ID")
    parser.add_argument("--devhub", dest="project", help="Existing PCL ID if known")
    parser.add_argument("--publish", action="store_true", help="Send public report via authenticated gh")
    for field in "branch note title description priority agent session percent pr commit dependency integration deployment verification".split():
        parser.add_argument("--" + field, type=int if field in ("percent", "pr") else str)
    args = {k: v for k, v in vars(parser.parse_args()).items() if v is not None}
    action, send = args.pop("action"), args.pop("publish")
    remote = args.pop("remote")
    if remote and action != "validate":
        parser.error("--remote is for validate only")
    if action == "validate":
        paths = list(ROOT.glob("updates/*.json")) + list(ROOT.glob("templates/*.json"))
        for path in paths:
            data = validate(json.loads(path.read_bytes()))
            if path.parent.name == "updates" and path.stem != data["id"]:
                raise ValueError("Incorrect report path")
        print("Validated", len(paths), "local reports")
        if remote:
            audit_remote()
        return
    branch = args.setdefault("branch", git("branch", "--show-current"))
    session = Path(git("rev-parse", "--git-path", "devhub-session"))
    if "session" not in args:
        try:
            with session.open("x") as stream:
                stream.write(str(uuid.uuid4()))
        except FileExistsError:
            pass
        args["session"] = session.read_text().strip()
    if action == "identify":
        print(branch, args["session"], identity())
        for name in ("ACTIVE", "FUTURE", "CHANGELOG"):
            for line in (ROOT.parent / (name + ".md")).read_text(encoding="utf8").splitlines():
                if line.startswith("#") and args.get("claim", branch) in line:
                    print(line)
        for commit in gh(f"repos/{REPO}/commits?sha={REF}&per_page=100"):
            try:
                data = verified_report(commit)
            except ValueError:
                continue
            if data["claim"] == args.get("claim", branch):
                print(data["at"], data["developer"], data["event"], data.get("project", ""), data["note"])
        return
    args.setdefault("agent", "Codex")
    if action == "start":
        args["percent"] = 10
    if "percent" in args:
        args["stage"] = "Testing" if args["percent"] >= 85 else "Building"
    data = validate(dict(args, event=action, developer=identity(), version=1, id=str(uuid.uuid4()),
                         at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    print(encode(data).decode())
    if send:
        print("Published", publish(data))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else "Check gh authentication, network and reporting branch before retrying.")
