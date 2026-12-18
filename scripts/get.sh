#!/bin/sh
# Get MUIOGO-AI on macOS or Linux with one line, in a terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/EAPD-DRB/MUIOGO-AI/main/scripts/get.sh | sh
#
# It makes sure git is there (on macOS it opens Apple's installer for the developer tools and
# waits for you to click Install), puts MUIOGO-AI in your home folder (or updates it), and runs
# the installer, which asks which countries to set up. Options go after `sh -s --`, e.g.
#   curl -fsSL .../get.sh | sh -s -- --country PHL,ETH
set -u

REPO="${MUIOGO_AI_REPO:-https://github.com/EAPD-DRB/MUIOGO-AI.git}"
BRANCH="${MUIOGO_AI_BRANCH:-main}"
TARGET="$HOME/MUIOGO-AI"
SHOWN="~/MUIOGO-AI"

DOTS="...................................................."
line() { printf '  %s %s ' "$1" "$(printf '%s' "$DOTS" | cut -c1-$((52 - ${#1})))"; }
fail() { printf 'FAILED\n\n  What went wrong: %s\n' "$1"; [ $# -gt 1 ] && printf '  %s\n' "$2"; exit 1; }
# Anything the person has to do shows like this, so it cannot be missed among the progress lines.
your_turn() {
    printf '\n  >>> YOUR TURN <<<\n'
    for msg in "$@"; do printf '  %s\n' "$msg"; done
    printf '\n'
}

echo
echo "  Getting MUIOGO-AI"
echo

# -- 1. git ------------------------------------------------------------------------------
line "git"
case "$(uname -s)" in
    Darwin)
        # Apple's developer tools hold git. /usr/bin/git exists without them (it only offers to
        # install them), so ask whether a working git is there in one of the two places it lives.
        CLT=/Library/Developer/CommandLineTools
        git_ok() {
            if xcode-select -p >/dev/null 2>&1 && git --version >/dev/null 2>&1; then return 0; fi
            # The command line tools work on their own when the selected Xcode does not (moved,
            # deleted, or its licence never accepted): use them, no password needed.
            if [ -x "$CLT/usr/bin/git" ] && DEVELOPER_DIR="$CLT" "$CLT/usr/bin/git" --version >/dev/null 2>&1; then
                DEVELOPER_DIR="$CLT"; export DEVELOPER_DIR; return 0
            fi
            return 1
        }
        if git_ok; then
            echo "found"
        elif xcode-select -p >/dev/null 2>&1 && git --version 2>&1 | grep -qi "licen"; then
            # Only Xcode is here, and its licence was never accepted: one command, which needs
            # the Mac's administrator password.
            echo "needs you"
            your_turn "Xcode's licence has to be accepted once. Type your Mac password below and" \
                      "press Enter (nothing shows while you type)."
            sudo xcodebuild -license accept </dev/tty || {
                line "git"
                fail "the licence was not accepted (wrong password, or this account is not an administrator)." \
                     "Ask an administrator to run: sudo xcodebuild -license accept   then paste the same line again."
            }
            git_ok || { line "git"; fail "git still does not run after accepting the licence." \
                        "Install the command line tools with: xcode-select --install   then paste the same line again."; }
            line "git"
            echo "ready"
        else
            echo "needs you"
            if ! xcode-select --install >/dev/null 2>&1; then
                fail "macOS did not offer to install its developer tools (which include git)." \
                     "Get 'Command Line Tools for Xcode' from https://developer.apple.com/download/all/   then paste the same line again."
            fi
            your_turn "A macOS window has opened: \"Install Command Line Developer Tools\"." \
                      "Click Install, then Agree. It takes about 5 to 15 minutes; this carries on by itself."
            waited=0
            seen=no
            gone=0
            until git_ok; do
                sleep 5
                waited=$((waited + 5))
                # The window closed without installing (Cancel): say so instead of waiting. Only
                # once the window was seen, so a slow start is never taken for a cancel.
                if pgrep -f "Install Command Line Developer Tools" >/dev/null 2>&1; then seen=yes; gone=0
                else gone=$((gone + 5)); fi
                if [ "$seen" = yes ] && [ "$gone" -ge 15 ] && ! git_ok; then
                    line "git"
                    fail "the developer tools were not installed (the window was closed or cancelled)." \
                         "Paste the same line again and click Install in the window that opens."
                fi
                if [ "$waited" -ge 3600 ]; then
                    line "git"
                    fail "the developer tools were not installed within an hour." \
                         "Paste the same line again and click Install in the window that opens."
                fi
            done
            echo "  Thanks: the developer tools are installed. Carrying on."
            echo
            line "git"
            echo "installed"
        fi
        ;;
    *)
        if git --version >/dev/null 2>&1; then
            echo "found"
        else
            hint="sudo apt install git   (Debian, Ubuntu)   or   sudo dnf install git   (Fedora)"
            fail "git is not installed, and installing it needs your password." \
                 "Install it with: $hint   then paste the same line again."
        fi
        ;;
esac

# -- 2. MUIOGO-AI ------------------------------------------------------------------------
line "MUIOGO-AI"
if [ -d "$TARGET/.git" ]; then
    pulled=no
    git -C "$TARGET" pull --ff-only --quiet >/dev/null 2>&1 && pulled=yes
    changes=$(git -C "$TARGET" status --porcelain --untracked-files=no 2>/dev/null)
    if [ ! -f "$TARGET/scripts/install.py" ]; then
        # An older copy, from before this installer: bring it up to date if it has no changes
        # of its own; never touch one that has.
        [ -n "$changes" ] && fail "$SHOWN is an older copy with changes of its own, so it was not updated." \
            "Rename it (for example to MUIOGO-AI-old), then paste the same line again."
        git -C "$TARGET" fetch --quiet "$REPO" "$BRANCH" >/dev/null 2>&1 \
            && git -C "$TARGET" checkout --quiet -B "$BRANCH" FETCH_HEAD >/dev/null 2>&1
        [ -f "$TARGET/scripts/install.py" ] || fail "could not update $SHOWN to the current version." \
            "Check the internet connection, then paste the same line again."
        echo "updated ($SHOWN)"
    elif [ "$pulled" = yes ]; then
        echo "up to date ($SHOWN)"
    else
        if [ -n "$changes" ]; then why="has changes of its own"
        else why="could not be updated (no internet, or it was switched to another version)"; fi
        echo "kept as it is"
        echo "       note: $SHOWN $why; the installer runs from it as it is."
    fi
elif [ -e "$TARGET" ]; then
    fail "$TARGET already exists and is not a copy of MUIOGO-AI." "Move or rename it, then paste the same line again."
else
    git clone --quiet --branch "$BRANCH" "$REPO" "$TARGET" >/dev/null 2>&1 \
        || fail "could not download MUIOGO-AI from $REPO." "Check the internet connection, then paste the same line again."
    echo "downloaded ($SHOWN)"
fi

# -- 3. the installer --------------------------------------------------------------------
# Under `curl | sh` the terminal is not this script's input; the installer asks its
# questions on the terminal itself.
exec sh "$TARGET/scripts/install.sh" "$@"
