#!/usr/bin/env python3
"""PreToolUse hook: hard-block git history/worktree writes and file deletion.

Reads the tool call as JSON on stdin. Exit code 2 blocks the call and shows
stderr to Claude. Exit 0 lets it through. Any crash or unreadable payload also
exits 2 (fail closed): with a hard rule, a silently broken hook is worse than a
loudly broken one.

Allowed on purpose: git status/diff/log/show, creating a branch, editing files
(including resolving merge-conflict markers). Everything below is blocked.
This is a backstop to permissions.deny in settings.json: prefix rules can be
sidestepped with flags like `git -C x commit`; this regex scan is looser.
"""
import json
import re
import sys


def block(reason: str) -> None:
    sys.stderr.write(
        "BLOCKED by project policy: " + reason + ".\n"
        "Do not retry via another tool, script or alias. Tell the user what you wanted to do "
        "and let them run it.\n"
    )
    sys.exit(2)


def check(cmd: str) -> str | None:
    seg = r"[^;&|\n]*?"  # stay inside one shell segment
    git = r"(?<![\w.-])git(?:\.exe)?(?![\w.-])"
    blocked_git = [
        "commit", "push", "pull", "merge", "rebase", "reset", "clean", "restore",
        "checkout", "cherry-pick", "revert", "am", "stash", "update-ref",
        "filter-branch", "commit-tree", "reflog", "gc", "prune", "rm",
    ]
    git_re = re.compile(
        git + seg + r"(?<![\w-])(?:" + "|".join(blocked_git) + r")(?![\w-])", re.I
    )
    branch_del_re = re.compile(
        git + seg + r"(?<![\w-])branch(?![\w-])" + seg
        + r"(?<!\S)(?:-d|-D|--delete|-m|-M|--move|-f|--force)(?!\S)",
        re.I,
    )
    delete_re = re.compile(
        r"(?<![\w./-])(?:rm|rmdir|unlink|shred|del|erase|rd)(?![\w-])"
        r"|Remove-Item|\bfind\b[^;&|\n]*\s-delete\b"
        r"|rmtree|os\.remove|os\.unlink|\.unlink\(",
        re.I,
    )
    if git_re.search(cmd):
        return ("git commit/push/pull/merge/rebase/reset/clean/restore/checkout/stash "
                "and similar are not allowed")
    if branch_del_re.search(cmd):
        return "deleting, renaming or force-moving branches is not allowed (creating a branch is fine)"
    if delete_re.search(cmd):
        return "deleting files or directories is not allowed; list them under 'Suggested deletions' for the user"
    return None


try:
    payload = json.load(sys.stdin)
    cmd = (payload.get("tool_input") or {}).get("command") or ""
    reason = check(cmd) if cmd else None
except Exception as exc:  # fail closed
    block("policy hook could not parse this call (" + type(exc).__name__ + ")")
    raise  # unreachable; block() exits

if reason:
    block(reason)
sys.exit(0)
