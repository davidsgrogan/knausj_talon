from talon import Module, app, ui
from talon.mac import applescript

mod = Module()

CHROME_BUNDLE = "com.google.Chrome"

# Lists the Chrome windows that have a Gmail tab, in Chrome's window order
# (most recently used first, regardless of desktop). One line per window:
#   <window id> TAB <gmail tab index> TAB <active tab title>
# Each "X of every window" below is ONE Apple Event; querying tab-by-tab took
# ~1.8s with ~50 tabs, this takes ~0.3s.
APPLE_SCRIPT_FIND_GMAIL_WINDOWS = """
-- Without this check, "tell application" would launch Chrome.
if application "Google Chrome" is not running then return ""

tell application "Google Chrome"
    set winIDs to id of every window
    set winTitles to title of active tab of every window
    set allURLs to URL of every tab of every window
end tell

set out to ""
repeat with i from 1 to (count of allURLs)
    set winURLs to item i of allURLs
    repeat with j from 1 to (count of winURLs)
        set tabURL to item j of winURLs
        -- Match on URL only: titles like "... Gmail Integration - Jetski"
        -- caused false positives. Skip non-text values (e.g. missing value
        -- for a crashed tab).
        if class of tabURL is text and tabURL starts with "https://mail.google.com/" then
            set out to out & (item i of winIDs) & tab & j & tab & (item i of winTitles) & linefeed
            exit repeat
        end if
    end repeat
end repeat
return out
"""


def find_gmail_windows() -> list[tuple[int, int, str]]:
    """Returns (chrome window id, gmail tab index, active tab title)."""
    result = []
    for line in applescript.run(APPLE_SCRIPT_FIND_GMAIL_WINDOWS).splitlines():
        if not line:
            continue
        window_id, tab_index, title = line.split("\t", 2)
        result.append((int(window_id), int(tab_index), title))
    return result


def talon_window_for(title: str, windows: list) -> ui.Window | None:
    """Maps a Chrome AppleScript window to a Talon window by its active tab title.

    Talon titles look like "<tab title> - Google Chrome - <profile>", sometimes
    with Chrome additions like "- High memory usage - 867 MB" in between, hence
    startswith. An empty title would match every window, so it never matches.
    """
    if not title:
        return None
    for w in windows:
        if w.title.startswith(title):
            return w
    return None


@mod.action_class
class UserActions:
    def focus_gmail_tab_action():
        """Find a Gmail tab in Chrome, preferring the current desktop, select
        it, and bring only its window to the front."""
        print("Talon action: focus_gmail_tab_action executing...")
        try:
            candidates = find_gmail_windows()
            if not candidates:
                print("Gmail tab not found or Chrome not running.")
                app.notify("Gmail Tab Focus", "Gmail tab not found or Chrome not running.")
                return

            chrome_windows = [w for w in ui.windows() if w.app.bundle == CHROME_BUNDLE]
            matched = [
                (window_id, tab_index, talon_window_for(title, chrome_windows))
                for window_id, tab_index, title in candidates
            ]
            # Talon marks windows on other desktops as hidden. Chrome's own
            # window order ignores desktops, so prefer one on this desktop.
            window_id, tab_index, talon_window = next(
                (m for m in matched if m[2] is not None and not m[2].hidden),
                matched[0],
            )

            # Making it Chrome's front (main) window matters: when focus()
            # activates Chrome, macOS switches to the desktop of Chrome's main
            # window, which otherwise could be a different one.
            applescript.run(f"""
tell application "Google Chrome"
    set gmailWindow to window id {window_id}
    set active tab index of gmailWindow to {tab_index}
    set index of gmailWindow to 1
end tell
""")

            if talon_window is not None:
                # Raises only this window. Chrome's "activate" and System
                # Events' "frontmost" raise every Chrome window.
                print(f"focusing Chrome window: {talon_window.title}")
                talon_window.focus()
            else:
                print("couldn't map Gmail window to a Talon window; activating all of Chrome")
                applescript.run('tell application "Google Chrome" to activate')
            print("Gmail tab focused successfully.")
        except Exception as e:
            # AppleScript errors arrive here as Python exceptions.
            print(f"Error executing focus_gmail_tab script: {e}")
            app.notify("Gmail Tab Focus Script Error", "Check Talon log for details.")
