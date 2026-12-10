#!/bin/sh
# Litestar SessionStart context hook — 100% POSIX sh + awk (zero Python/jq dependencies).
# Supports: --harness <agy|claude|codex|cursor|opencode|json> --project <dir>

set -eu

if [ "${LITESTAR_SKILLS_HOOK_DISABLE:-0}" = "1" ] || [ "${LITESTAR_SKILLS_HOOK_DISABLE:-}" = "true" ]; then
  printf '{}\n'
  exit 0
fi

HARNESS="claude"
PROJECT_DIR=""

while [ $# -gt 0 ]; do
  case "$1" in
    --harness)
      HARNESS="${2:-claude}"
      shift 2
      ;;
    --harness=*)
      HARNESS="${1#*=}"
      shift 1
      ;;
    --project)
      PROJECT_DIR="${2:-}"
      shift 2
      ;;
    --project=*)
      PROJECT_DIR="${1#*=}"
      shift 1
      ;;
    *)
      shift
      ;;
  esac
done

# Suppress duplicate Claude hook execution when running inside Cursor IDE.
if [ "$HARNESS" = "claude" ] && [ -n "${CURSOR_VERSION:-}" ]; then
  printf '{"continue":true}\n'
  exit 0
fi

STDIN_JSON=""
if [ ! -t 0 ]; then
  STDIN_JSON=$(cat || true)
fi

emit_quiet() {
  case "$HARNESS" in
    agy|antigravity)
      printf '{}\n'
      ;;
    opencode)
      ;;
    json)
      printf '{"detected_skills":[],"context":""}\n'
      ;;
    cursor|claude|codex|vscode|*)
      printf '{"continue":true}\n'
      ;;
  esac
}

PARENT_CONV_ID=""
if [ -n "$STDIN_JSON" ]; then
  PARENT_CONV_ID=$(printf '%s\n' "$STDIN_JSON" | awk '
    { buf = buf " " $0 }
    END {
      if (match(buf, /"parent(ConversationId|_conversation_id)"[[:space:]]*:[[:space:]]*"[^"]+"/)) {
        s = substr(buf, RSTART, RLENGTH)
        sub(/^.*"parent(ConversationId|_conversation_id)"[[:space:]]*:[[:space:]]*"/, "", s)
        sub(/"$/, "", s)
        print s
        exit
      }
    }
  ')
fi

if [ -n "$PARENT_CONV_ID" ]; then
  emit_quiet
  exit 0
fi

if [ -z "$PROJECT_DIR" ] && [ -n "$STDIN_JSON" ]; then
  PROJECT_DIR=$(printf '%s\n' "$STDIN_JSON" | awk '
    {
      buf = buf " " $0
    }
    END {
      if (match(buf, /"workspacePaths"[[:space:]]*:[[:space:]]*\[[[:space:]]*"[^"]+"/)) {
        s = substr(buf, RSTART, RLENGTH)
        sub(/^.*"workspacePaths"[[:space:]]*:[[:space:]]*\[[[:space:]]*"/, "", s)
        sub(/"$/, "", s)
        gsub(/\\\\/, "/", s)
        print s
        exit
      }
      if (match(buf, /"workspace_roots"[[:space:]]*:[[:space:]]*\[[[:space:]]*"[^"]+"/)) {
        s = substr(buf, RSTART, RLENGTH)
        sub(/^.*"workspace_roots"[[:space:]]*:[[:space:]]*\[[[:space:]]*"/, "", s)
        sub(/"$/, "", s)
        gsub(/\\\\/, "/", s)
        print s
        exit
      }
      if (match(buf, /"cwd"[[:space:]]*:[[:space:]]*"[^"]+"/)) {
        s = substr(buf, RSTART, RLENGTH)
        sub(/^.*"cwd"[[:space:]]*:[[:space:]]*"/, "", s)
        sub(/"$/, "", s)
        gsub(/\\\\/, "/", s)
        print s
        exit
      }
      if (match(buf, /"workspaceRoot"[[:space:]]*:[[:space:]]*"[^"]+"/)) {
        s = substr(buf, RSTART, RLENGTH)
        sub(/^.*"workspaceRoot"[[:space:]]*:[[:space:]]*"/, "", s)
        sub(/"$/, "", s)
        gsub(/\\\\/, "/", s)
        print s
        exit
      }
    }
  ')
fi

if [ -z "$PROJECT_DIR" ]; then
  PROJECT_DIR="${CURSOR_PROJECT_DIR:-${CLAUDE_PROJECT_DIR:-$(pwd)}}"
fi

json_escape() {
  awk '
    BEGIN { ORS = "" }
    {
      gsub(/\\/, "\\\\")
      gsub(/"/, "\\\"")
      gsub(/\r/, "")
      gsub(/\t/, "\\t")
      if (NR > 1) printf "\\n"
      printf "%s", $0
    }
  '
}

SKILLS=""
SKILLS_JSON=""

add_skill() {
  skill_name="$1"
  case " $SKILLS " in
    *" $skill_name "*) return ;;
  esac
  if [ -z "$SKILLS" ]; then
    SKILLS="$skill_name"
    SKILLS_JSON="\"$skill_name\""
  else
    SKILLS="$SKILLS $skill_name"
    SKILLS_JSON="$SKILLS_JSON, \"$skill_name\""
  fi
}

PYPROJECT="$PROJECT_DIR/pyproject.toml"
OWN_PACKAGE=""
IS_PLUGIN_REPO=0
IS_UPSTREAM=0
HAS_CORE=0

if [ -f "$PYPROJECT" ]; then
  OWN_PACKAGE=$(awk '
    /^\[project\]/ { in_proj=1; next }
    /^\[/ { in_proj=0 }
    in_proj && /^[[:space:]]*name[[:space:]]*=/ {
      line = $0
      sub(/^[^=]*=[[:space:]]*"/, "", line)
      sub(/".*$/, "", line)
      gsub(/_/, "-", line)
      print tolower(line)
      exit
    }
  ' "$PYPROJECT" 2>/dev/null || true)

  case "$OWN_PACKAGE" in
    litestar-skills)
      IS_PLUGIN_REPO=1
      ;;
    litestar|advanced-alchemy|sqlspec|msgspec|litestar-granian|litestar-saq|litestar-queues|litestar-security|litestar-autowire|litestar-vite|litestar-htmx|litestar-mcp|litestar-email|pytest-databases|polyfactory)
      IS_UPSTREAM=1
      HAS_CORE=1
      ;;
  esac

  if [ "$IS_PLUGIN_REPO" -eq 1 ]; then
    add_skill "litestar-styleguide"
  else
    DEP_TEXT=$(awk '
      function strip_comment(s, out, i, ch, quote, esc) {
        out = ""
        quote = ""
        esc = 0
        for (i = 1; i <= length(s); i++) {
          ch = substr(s, i, 1)
          if (quote != "") {
            out = out ch
            if (quote == "\"" && esc) {
              esc = 0
            } else if (quote == "\"" && ch == "\\") {
              esc = 1
            } else if (ch == quote) {
              quote = ""
            }
          } else if (ch == "\"" || ch == "\047") {
            quote = ch
            out = out ch
          } else if (ch == "#") {
            break
          } else {
            out = out ch
          }
        }
        return out
      }
      function bracket_delta(s, delta, i, ch, quote, esc) {
        delta = 0
        quote = ""
        esc = 0
        for (i = 1; i <= length(s); i++) {
          ch = substr(s, i, 1)
          if (quote != "") {
            if (quote == "\"" && esc) {
              esc = 0
            } else if (quote == "\"" && ch == "\\") {
              esc = 1
            } else if (ch == quote) {
              quote = ""
            }
          } else if (ch == "\"" || ch == "\047") {
            quote = ch
          } else if (ch == "[") {
            delta++
          } else if (ch == "]") {
            delta--
          }
        }
        return delta
      }
      /^[[:space:]]*\[/ {
        header = $0
        sub(/^[[:space:]]*\[+/, "", header)
        sub(/\]+.*$/, "", header)
        gsub(/[[:space:]]/, "", header)
        in_project = (header == "project")
        in_dep_section = 0
        if (header == "project.optional-dependencies" || header == "dependency-groups" || header == "build-system") in_dep_section = 1
        if (header ~ /^tool\.poetry\.(dependencies|dev-dependencies|group\..*dependencies)$/) in_dep_section = 1
        if (header ~ /^tool\.uv\.(dev-dependencies|sources|override-dependencies|constraint-dependencies)$/) in_dep_section = 1
        if (header ~ /^tool\.(pytest|zensical|mkdocstrings)/) in_dep_section = 1
        in_deps_array = 0
        deps_depth = 0
        next
      }
      {
        line = strip_comment($0)
        if (in_dep_section) {
          print line
          next
        }
        if (in_project) {
          if (line ~ /^[[:space:]]*dependencies[[:space:]]*=/) {
            print line
            deps_depth = bracket_delta(line)
            if (deps_depth > 0) in_deps_array = 1
            next
          }
          if (in_deps_array) {
            print line
            deps_depth += bracket_delta(line)
            if (deps_depth <= 0) {
              in_deps_array = 0
              deps_depth = 0
            }
          }
        }
      }
    ' "$PYPROJECT" 2>/dev/null || true)

    has_dep() {
      printf '%s\n' "$DEP_TEXT" | grep -Eiq "$1"
    }

    has_dep "(^|[^a-z0-9_-])litestar([^a-z0-9_-]|$)" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar" ] && add_skill "litestar" || true; }
    has_dep "advanced[-_]alchemy" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "advanced-alchemy" ] && add_skill "advanced-alchemy" || true; }
    has_dep "sqlspec" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "sqlspec" ] && add_skill "sqlspec" || true; }
    has_dep "msgspec" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "msgspec" ] && add_skill "msgspec" || true; }
    has_dep "litestar[-_]granian" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-granian" ] && add_skill "litestar-granian" || true; }
    has_dep "litestar[-_]saq" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-saq" ] && add_skill "litestar-saq" || true; }
    has_dep "litestar[-_]queues" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-queues" ] && add_skill "litestar-queues" || true; }
    has_dep "litestar[-_]security" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-security" ] && add_skill "litestar-security" || true; }
    has_dep "litestar[-_]autowire" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-autowire" ] && add_skill "litestar-autowire" || true; }
    has_dep "litestar[-_]vite" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-vite" ] && add_skill "litestar-vite" || true; }
    has_dep "litestar[-_]htmx" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-htmx" ] && add_skill "litestar-htmx" || true; }
    has_dep "litestar[-_]mcp" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-mcp" ] && add_skill "litestar-mcp" || true; }
    has_dep "litestar[-_]email" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "litestar-email" ] && add_skill "litestar-email" || true; }
    has_dep "pytest[-_]databases" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "pytest-databases" ] && add_skill "pytest-databases" || true; }
    has_dep "polyfactory" && { HAS_CORE=1; [ "$OWN_PACKAGE" != "polyfactory" ] && add_skill "polyfactory" || true; }
    has_dep "litestar[-_]sphinx[-_]theme" && { HAS_CORE=1; add_skill "litestar-docs"; }

    if [ "$HAS_CORE" -eq 1 ]; then
      has_dep "granian" && [ "$OWN_PACKAGE" != "litestar-granian" ] && add_skill "litestar-granian" || true
      has_dep "google[-_]adk|google[-_]genai" && [ "$OWN_PACKAGE" != "litestar-mcp" ] && add_skill "litestar-mcp" || true
      has_dep "pytest" && add_skill "litestar-testing" || true
      has_dep "zensical|mkdocstrings|shibuya" && add_skill "litestar-docs" || true
    fi
  fi
fi

if [ "$HAS_CORE" -eq 1 ] && [ "$IS_PLUGIN_REPO" -eq 0 ]; then
  if [ -f "$PROJECT_DIR/zensical.toml" ] || [ -f "$PROJECT_DIR/docs/conf.py" ]; then
    add_skill "litestar-docs"
  fi
  if [ -f "$PROJECT_DIR/vite.config.ts" ] || [ -f "$PROJECT_DIR/vite.config.js" ] || [ -f "$PROJECT_DIR/vite.config.mjs" ]; then
    [ "$OWN_PACKAGE" != "litestar-vite" ] && add_skill "litestar-vite" || true
  fi
  if [ -f "$PROJECT_DIR/alembic.ini" ] && [ "$OWN_PACKAGE" != "advanced-alchemy" ] && [ "$OWN_PACKAGE" != "sqlspec" ]; then
    add_skill "advanced-alchemy"
  fi
  if [ -f "$PROJECT_DIR/Dockerfile" ] || [ -f "$PROJECT_DIR/Containerfile" ]; then
    add_skill "litestar-deployment"
  fi
  add_skill "litestar-styleguide"
fi

if [ -z "$SKILLS" ] && [ "$IS_UPSTREAM" -eq 0 ] && [ "$IS_PLUGIN_REPO" -eq 0 ]; then
  emit_quiet
  exit 0
fi

if [ "$IS_PLUGIN_REPO" -eq 1 ]; then
  CONTEXT="Litestar skills plugin workspace (skills: ${SKILLS}). Follow skills/litestar-styleguide and validate all changes with make check."
elif [ "$IS_UPSTREAM" -eq 1 ]; then
  CONTEXT="Litestar upstream package workspace ('${OWN_PACKAGE}'; companion skills: ${SKILLS}). Treat this repository's own source code and tests as the authority over its consumer skill; keep async I/O and PEP 604 unions (T | None)."
else
  CONTEXT="Litestar ecosystem detected in workspace (skills: ${SKILLS}). Load the matching skill before writing, refactoring, or reviewing code; match the project's existing stack (SQLSpec vs Advanced Alchemy, Provide vs Dishka, msgspec vs Pydantic, Zensical vs Sphinx); keep handlers, guards, dependencies, and I/O async with PEP 604 unions (T | None)."
fi

ESCAPED=$(printf '%s' "$CONTEXT" | json_escape)

case "$HARNESS" in
  agy|antigravity)
    printf '{"injectSteps":[{"systemMessage":{"systemMessage":"%s"}}]}\n' "$ESCAPED"
    ;;
  cursor)
    printf '{"continue":true,"additional_context":"%s"}\n' "$ESCAPED"
    ;;
  opencode)
    printf '%s\n' "$CONTEXT"
    ;;
  json)
    printf '{"detected_skills":[%s],"context":"%s"}\n' "$SKILLS_JSON" "$ESCAPED"
    ;;
  claude|codex|vscode|*)
    printf '{"continue":true,"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"%s"}}\n' "$ESCAPED"
    ;;
esac
