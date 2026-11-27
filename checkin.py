#!/usr/bin/env python3
"""Synthetic-only, stdout-only Markdown project check-in."""
import argparse
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
FIXTURES = BASE / "fixtures"
STATES = ["verified complete", "reported", "planned", "blocked", "unknown"]
MAX_BYTES = 32768


def sources(root):
    root = Path(root)
    if root.is_symlink():
        raise ValueError("symlink root rejected")
    root = root.resolve(strict=True)
    if not root.is_relative_to(FIXTURES.resolve()) or root == FIXTURES.resolve():
        raise ValueError("root must be a case directory inside local_meenu/fixtures")
    if any(part.startswith(".") for part in root.relative_to(FIXTURES.resolve()).parts):
        raise ValueError("hidden root rejected")
    paths = sorted(root.rglob("*"))
    if len(paths) > 100:
        raise ValueError("too many source entries")
    docs, total = {}, 0
    for path in paths:
        if path.is_symlink():
            raise ValueError("symlinks rejected")
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            raise ValueError("hidden sources rejected")
        if path.is_dir():
            continue
        if path.suffix != ".md":
            raise ValueError("only Markdown sources approved")
        if not path.resolve().is_relative_to(root):
            raise ValueError("source escaped root")
        size = path.stat().st_size
        total += size
        if total > MAX_BYTES:
            raise ValueError("source size limit exceeded")
        docs[rel.as_posix()] = path.read_text(encoding="utf-8")
    if not docs:
        raise ValueError("no Markdown sources")
    return docs


def sections(docs):
    result = {}
    for file, text in docs.items():
        heading, lines = None, []
        def save():
            if heading is not None:
                anchor = re.sub(r"[^a-z0-9 -]", "", heading.lower()).replace(" ", "-")
                ref = file + "#" + anchor
                if ref in result:
                    raise ValueError("duplicate heading reference")
                result[ref] = (heading, "\n".join(lines))
        for line in text.splitlines():
            if line.startswith("## "):
                save()
                heading, lines = line[3:].strip(), []
            else:
                lines.append(line)
        save()
    return result


def baseline(docs):
    parts = sections(docs)
    groups = {}
    for ref, (heading, body) in parts.items():
        fields = {}
        for line in body.splitlines():
            match = re.fullmatch(r"(Task|Date|State|Evidence|Next): (.+)", line)
            if match:
                key, value = match.groups()
                if key in fields:
                    raise ValueError("duplicate field in " + ref)
                fields[key] = value.strip()
        if "Task" not in fields:
            continue
        date = fields.get("Date", "")
        from datetime import date as calendar_date
        try:
            calendar_date.fromisoformat(date)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                raise ValueError("date must use YYYY-MM-DD")
        except ValueError:
            raise ValueError("missing or invalid date in " + ref)
        state = fields.get("State", "unknown")
        if state not in STATES:
            state = "unknown"
        evidence = fields.get("Evidence", "")
        if state == "verified complete":
            # A status assertion alone is never verification.
            if evidence not in parts or "Result: PASS" not in parts[evidence][1].splitlines():
                state = "reported"
        item = {"task": fields["Task"], "status": state, "source": ref,
                "evidence": evidence if evidence in parts else "",
                "next": fields.get("Next", "Check the missing status evidence."),
                "date": date}
        groups.setdefault(fields["Task"], []).append(item)
    items = []
    for task, history in sorted(groups.items()):
        history.sort(key=lambda item: (item["date"], item["source"]))
        latest = dict(history[-1])
        states = {item["status"] for item in history if item["date"] == latest["date"]}
        if len(states) > 1:
            latest["status"] = "unknown"
            latest["next"] = "Resolve conflicting same-date status notes."
        latest["conflicts"] = [item["source"] for item in history[:-1]
                               if item["status"] != latest["status"]]
        items.append(latest)
    if not items:
        raise ValueError("no structured tasks; use the documented Markdown fields")
    return {"items": items, "actions": [i["source"] for i in items
                                       if i["status"] != "verified complete"][:3]}


def markdown(result):
    def cell(text):
        return str(text).replace("|", "\\|").replace("\n", " ")
    rows = ["# Synthetic project check-in", "",
            "Verified means supported by synthetic fixture evidence, not live project verification.",
            "", "| Task | Status | Source | Evidence | Smallest next check |",
            "| --- | --- | --- | --- | --- |"]
    conflicts = []
    for item in result["items"]:
        ref = item["source"]
        rows.append("| " + " | ".join(map(cell, [
            item["task"], item["status"], "[" + ref + "](" + ref + ")",
            ("[" + item["evidence"] + "](" + item["evidence"] + ")") if item["evidence"] else "—", item["next"]])) + " |")
        if item["conflicts"]:
            conflicts.append("Conflict for " + cell(item["task"]) + ": " +
                             ", ".join(item["conflicts"]) + "; latest dated note used unless tied.")
    if conflicts:
        rows.extend(["", *conflicts])
    rows.extend(["", "## Next actions", ""])
    by_ref = {i["source"]: i for i in result["items"]}
    for n, ref in enumerate(result["actions"], 1):
        rows.append(str(n) + ". " + cell(by_ref[ref]["next"]) + " ([" + ref + "](" + ref + "))")
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        docs = sources(args.root)
        result = baseline(docs)
        print(json.dumps(result, indent=2) if args.json else markdown(result))
        return 0
    except Exception as error:
        print("Check-in stopped: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
