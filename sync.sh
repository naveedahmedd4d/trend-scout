#!/bin/sh
# Bring the local copy of trend-scout up to date with the newest daily report.
# The cloud task pushes to main; if its environment only allows claude/* branches,
# it pushes to claude/trend-reports instead, and this merges that too.
set -e
cd "$(dirname "$0")"
git fetch --quiet origin
git merge --quiet --ff-only origin/main 2>/dev/null || git merge --quiet --no-edit origin/main
if git rev-parse --verify --quiet origin/claude/trend-reports >/dev/null; then
  git merge --quiet --no-edit origin/claude/trend-reports
fi
echo "trend-scout: $(head -1 latest.md 2>/dev/null || echo 'no report yet')"
