#!/usr/bin/env bash
# TTRPG GM Assistant - macOS & Linux Launcher

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

echo "==================================================="
echo "             TTRPG GM Assistant"
echo "==================================================="
echo ""

# 0. Check for stable updates (if git is available and repo is cloned)
DID_GIT_UPDATE=0
if [ -d "$SCRIPT_DIR/.git" ] && command -v git &> /dev/null; then
    echo "[UPDATE] Checking for updates from repository..."
    PRE_HEAD=$(git rev-parse --short HEAD 2>/dev/null || true)
    if ! PULL_ERR=$(git pull --ff-only 2>&1); then
        echo "[UPDATE] Warning: Could not auto-update from repository (offline, Git auth expired, or local edits). Continuing with current version."
        if [ -n "$PULL_ERR" ]; then
            echo "$PULL_ERR"
        fi
    fi
    POST_HEAD=$(git rev-parse --short HEAD 2>/dev/null || true)
    if [ -n "$PRE_HEAD" ] && [ -n "$POST_HEAD" ] && [ "$PRE_HEAD" != "$POST_HEAD" ]; then
        echo "[UPDATE] Client updated from $PRE_HEAD to $POST_HEAD!"
        mkdir -p "$SCRIPT_DIR/backend/data"
        UPDATED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ" 2>/dev/null || echo "")
        printf '{"previous_commit":"%s","current_commit":"%s","updated_at":"%s"}\n' "$PRE_HEAD" "$POST_HEAD" "$UPDATED_AT" > "$SCRIPT_DIR/backend/data/.last_update_state.json"
        DID_GIT_UPDATE=1
    fi
fi

# 0b. If bundled portable Python exists alongside launcher, boot directly in portable mode
if [ -x "$SCRIPT_DIR/python/bin/python3" ]; then
    export GM_ASSISTANT_PORTABLE=1
    export GM_ASSISTANT_OPEN_BROWSER=1
    cd "$SCRIPT_DIR/backend"
    echo "Starting TTRPG GM Assistant (portable runtime)..."
    exec "$SCRIPT_DIR/python/bin/python3" app.py
fi

# 1. Check for Python 3
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] Python 3 is not installed or not found in your PATH."
    echo "Please install Python 3.10, 3.11, or 3.12."
    exit 1
fi

# 2. Setup Virtual Environment on first run
if [ ! -f "$SCRIPT_DIR/.venv/bin/python" ]; then
    echo "[SETUP] First-time setup detected."
    echo "Creating isolated Python virtual environment (.venv)..."
    python3 -m venv "$SCRIPT_DIR/.venv"
    if [ $? -ne 0 ]; then
        echo "[ERROR] Failed to create virtual environment."
        exit 1
    fi
    echo "Installing base application dependencies..."
    "$SCRIPT_DIR/.venv/bin/python" -m pip install --upgrade pip --quiet
    "$SCRIPT_DIR/.venv/bin/pip" install -r "$SCRIPT_DIR/backend/requirements.txt"
    if [ $? -ne 0 ]; then
        echo "[ERROR] Failed to install application dependencies."
        exit 1
    fi
    "$SCRIPT_DIR/.venv/bin/python" -c "import hashlib; print(hashlib.sha256(open('backend/requirements.txt','rb').read()).hexdigest())" > "$SCRIPT_DIR/.venv/.req_hash"
    echo "[SETUP] Core environment successfully configured!"
    echo ""
elif [ "$DID_GIT_UPDATE" -eq 1 ] && [ -f "$SCRIPT_DIR/.venv/bin/pip" ]; then
    CUR_HASH=$("$SCRIPT_DIR/.venv/bin/python" -c "import hashlib; print(hashlib.sha256(open('backend/requirements.txt','rb').read()).hexdigest())" 2>/dev/null || echo "")
    PREV_HASH=$(cat "$SCRIPT_DIR/.venv/.req_hash" 2>/dev/null || echo "")
    if [ -n "$CUR_HASH" ] && [ "$CUR_HASH" != "$PREV_HASH" ]; then
        echo "[UPDATE] requirements.txt changed; syncing dependencies..."
        "$SCRIPT_DIR/.venv/bin/pip" install -r "$SCRIPT_DIR/backend/requirements.txt" --quiet && echo "$CUR_HASH" > "$SCRIPT_DIR/.venv/.req_hash" || true
    fi
fi

# 3. Check if Port 8000 is running
if lsof -Pi :8000 -sTCP:LISTEN -t >/dev/null ; then
    echo "An instance is already running on port 8000."
    if command -v open &> /dev/null; then
        open "http://localhost:8000"
    elif command -v xdg-open &> /dev/null; then
        xdg-open "http://localhost:8000"
    fi
    exit 0
fi

# 4. Start Backend Server
cd "$SCRIPT_DIR/backend"
export GM_ASSISTANT_OPEN_BROWSER=1
echo "Starting TTRPG GM Assistant..."
echo "(Press Ctrl+C to stop the server)"
echo ""

"$SCRIPT_DIR/.venv/bin/python" app.py
