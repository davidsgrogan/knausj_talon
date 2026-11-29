from dataclasses import dataclass

from talon import Module, app, ui
from talon.mac import applescript

mod = Module()
mod.list("chrome_site", desc="Sites for '<site> please': spoken form -> space-separated URL prefixes")

CHROME_BUNDLE = "com.google.Chrome"
# Installed web apps (PWAs) run under app shims with bundle ids like
# com.google.Chrome.app.<extension id>. Their windows are hosted by the shim,
# so Talon lists them under the shim app, with empty titles.
PWA_BUNDLE_PREFIX = CHROME_BUNDLE + ".app."

# Lists every Chrome window, in Chrome's window order, one line each:
#   <id> TAB <is pwa> TAB <left,top,right,bottom> TAB <match tab index or 0> TAB <active tab title>
# where the match tab is the first tab whose URL starts with any of {prefixes}.
# Each "X of every window" is ONE Apple Event; querying tab-by-tab took ~1.8s
# with ~50 tabs, this takes ~0.3s.
APPLE_SCRIPT_LIST_WINDOWS = """
-- Without this check, "tell application" would launch Chrome.
if application "Google Chrome" is not running then return ""

set prefixes to {prefixes}

tell application "Google Chrome"
    set winIDs to id of every window
    -- PWA windows report closeable false (and empty names); normal ones true.
    set winCloseable to closeable of every window
    set winBounds to bounds of every window
    set winTitles to title of active tab of every window
    set allURLs to URL of every tab of every window
end tell

set out to ""
repeat with i from 1 to (count of allURLs)
    set winURLs to item i of allURLs
    set matchIndex to 0
    repeat with j from 1 to (count of winURLs)
        set tabURL to item j of winURLs
        -- Skip non-text values (e.g. missing value for a crashed tab).
        if class of tabURL is text then
            repeat with prefix in prefixes
                if tabURL starts with (contents of prefix) then
                    set matchIndex to j
                    exit repeat
                end if
            end repeat
        end if
        if matchIndex is not 0 then exit repeat
    end repeat
    if item i of winCloseable then
        set isPWA to 0
    else
        set isPWA to 1
    end if
    set b to item i of winBounds
    set out to out & (item i of winIDs) & tab & isPWA & tab & (item 1 of b) & "," & (item 2 of b) & "," & (item 3 of b) & "," & (item 4 of b) & tab & matchIndex & tab & (item i of winTitles) & linefeed
end repeat
return out
"""


@dataclass
class ChromeWindow:
    id: int
    is_pwa: bool
    bounds: tuple[float, float, float, float]
    match_tab_index: int  # 0 if no tab matches
    title: str  # active tab title
    talon_window: ui.Window | None = None


def applescript_string(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def list_chrome_windows(prefixes: list[str]) -> list[ChromeWindow]:
    as_list = "{" + ", ".join(f'"{applescript_string(p)}"' for p in prefixes) + "}"
    script = APPLE_SCRIPT_LIST_WINDOWS.replace("{prefixes}", as_list)
    result = []
    for line in applescript.run(script).splitlines():
        if not line:
            continue
        window_id, is_pwa, bounds, tab_index, title = line.split("\t", 4)
        left, top, right, bottom = (float(n) for n in bounds.split(","))
        result.append(
            ChromeWindow(int(window_id), is_pwa == "1", (left, top, right, bottom), int(tab_index), title)
        )
    return result


def find_talon_window(cw: ChromeWindow) -> ui.Window | None:
    """Maps a Chrome AppleScript window to a Talon window."""
    if cw.is_pwa:
        # PWA windows have empty titles in both Chrome's AppleScript and
        # Talon, so position and size are all there is to go on.
        left, top, right, bottom = cw.bounds
        for w in ui.windows():
            # Check the bundle before touching rect: some windows (e.g.
            # Control Center's) raise "Could not get window rect."
            if not (w.app.bundle or "").startswith(PWA_BUNDLE_PREFIX):
                continue
            try:
                r = w.rect
            except Exception:
                continue
            if (
                abs(r.x - left) < 2
                and abs(r.y - top) < 2
                and abs(r.x + r.width - right) < 2
                and abs(r.y + r.height - bottom) < 2
            ):
                return w
        return None
    # Talon titles look like "<tab title> - Google Chrome - <profile>",
    # sometimes with Chrome additions like "- High memory usage - 867 MB" in
    # between, hence startswith. An empty title would match every window.
    if not cw.title:
        return None
    for w in ui.windows():
        if w.app.bundle == CHROME_BUNDLE and w.title.startswith(cw.title):
            return w
    return None


def pick(windows: list[ChromeWindow]) -> ChromeWindow | None:
    """Prefers a window on the current desktop (Talon marks windows on other
    desktops as hidden). Chrome's own window order ignores desktops."""
    for cw in windows:
        if cw.talon_window is not None and not cw.talon_window.hidden:
            return cw
    return windows[0] if windows else None


def focus(cw: ChromeWindow):
    if cw.talon_window is not None:
        # Raises only this window. Chrome's "activate" and System Events'
        # "frontmost" raise every Chrome window.
        # The title is from before the tab switch, so it may name another tab.
        print(f"focusing window titled {cw.talon_window.title!r} before the tab switch ({cw.talon_window.app.name})")
        cw.talon_window.focus()
    else:
        print("couldn't map Chrome window to a Talon window; activating all of Chrome")
        applescript.run('tell application "Google Chrome" to activate')


def select_tab(cw: ChromeWindow, tab_script: str):
    """Runs tab_script on the window, then (for normal windows) makes it
    Chrome's front (main) window. That matters: when focus() activates Chrome,
    macOS switches to the desktop of Chrome's main window, which otherwise
    could be a different one. PWA windows are activated via their own app."""
    reorder = "" if cw.is_pwa else "set index of targetWindow to 1"
    applescript.run(f"""
tell application "Google Chrome"
    set targetWindow to window id {cw.id}
    {tab_script}
    {reorder}
end tell
""")


@mod.action_class
class UserActions:
    def focus_chrome_site(prefix: str):
        """Focus a Chrome tab (or PWA window) whose URL starts with prefix,
        preferring the current desktop. If none, open prefix in a new tab.

        prefix may be several space-separated URL prefixes: a tab matching any
        of them counts, and the first one is opened when none match."""
        print(f"focus_chrome_site({prefix!r})")
        try:
            prefixes = prefix.split()
            windows = list_chrome_windows(prefixes)
            for cw in windows:
                cw.talon_window = find_talon_window(cw)

            target = pick([cw for cw in windows if cw.match_tab_index])
            if target:
                select_tab(target, f"set active tab index of targetWindow to {target.match_tab_index}")
                focus(target)
                return

            # No matching tab: open one in a normal window on this desktop.
            url = applescript_string(prefixes[0])
            target = next(
                (
                    cw
                    for cw in windows
                    if not cw.is_pwa and cw.talon_window is not None and not cw.talon_window.hidden
                ),
                None,
            )
            if target:
                print(f"no tab matches {prefix!r}; opening {prefixes[0]} in a new tab")
                select_tab(target, f'make new tab at end of tabs of targetWindow with properties {{URL:"{url}"}}')
                focus(target)
            else:
                # No Chrome window on this desktop (or Chrome not running).
                # A new window opens on the current desktop, and activate
                # can't raise other Chrome windows here because there are none.
                print(f"no tab matches {prefix!r} and no Chrome window here; opening {prefixes[0]} in a new window")
                applescript.run(f"""
tell application "Google Chrome"
    make new window
    set URL of active tab of front window to "{url}"
    activate
end tell
""")
        except Exception as e:
            # AppleScript errors arrive here as Python exceptions.
            print(f"Error in focus_chrome_site({prefix!r}): {e}")
            app.notify("Chrome site focus error", "Check Talon log for details.")
