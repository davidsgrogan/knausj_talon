from talon import Module, actions, app, ui
from talon.mac import applescript

mod = Module()

# Store the AppleScript code as a multi-line string
# This version returns true on success, false if not found/not running
APPLE_SCRIPT_FOCUS_GMAIL = """
set foundGmailTab to false
set targetWindowObject to missing value
set targetTabIndex to -1

try
    -- Check if Chrome is running AND has windows (prevents error if launched but no window yet)
    if application "Google Chrome" is not running then
        return false -- Indicate Chrome not running
    end if
    -- Check if there are any windows to iterate through
    if windows of application "Google Chrome" is {} then
         return false -- Indicate Chrome running but no windows
    end if

    tell application "Google Chrome"
        -- Fetch every tab URL in ONE Apple Event (a list of lists, in window
        -- order). Querying tab-by-tab took ~1.8s with ~50 tabs; this ~0.2s.
        set allURLs to URL of every tab of every window

        -- Search locally; no more Apple Events needed.
        -- Match on URL only: titles like "... Gmail Integration - Jetski" caused false positives
        repeat with i from 1 to (count of allURLs)
            set winURLs to item i of allURLs
            repeat with j from 1 to (count of winURLs)
                set tabURL to item j of winURLs
                -- Skip non-text values (e.g. missing value for a crashed tab)
                if class of tabURL is text and tabURL starts with "https://mail.google.com/" then
                    set foundGmailTab to true
                    set targetWindowObject to window i
                    set targetTabIndex to j
                    exit repeat
                end if
            end repeat -- end tab loop
            if foundGmailTab then exit repeat -- Exit window loop if found
        end repeat -- end window loop

        -- If found, bring the Gmail window to the front of Chrome's windows and select the tab
        if foundGmailTab and targetWindowObject is not missing value then
            set index of targetWindowObject to 1
            set active tab index of targetWindowObject to targetTabIndex
            -- Don't "activate" here: like a Dock click, it raises EVERY Chrome
            -- window, covering other apps. Python focuses just this window.
            return title of active tab of targetWindowObject
        end if
    end tell -- end tell Google Chrome

    return false -- Indicate tab not found

on error mainError number mainErrNum
    -- Propagate error back to Talon/Python to be caught
    error "AppleScript Error: " & mainError number mainErrNum
end try
"""

def focus_chrome_window(tab_title: str):
    """Focus only the Chrome window whose active tab is tab_title.

    Chrome's AppleScript "activate" and System Events' "frontmost" both raise
    every Chrome window, covering other apps. Talon's Window.focus() targets
    one window. Talon window titles look like
    "<tab title> - Google Chrome - <profile>", hence startswith.
    """
    for w in ui.windows():
        if w.app.bundle == "com.google.Chrome" and w.title.startswith(tab_title):
            print(f"focusing Chrome window: {w.title}")
            w.focus()
            return
    # Not found, e.g. the window is on another desktop, which Talon's window
    # list doesn't include. Fall back to activating Chrome (raises all windows).
    print(f"no Talon window titled {tab_title!r}; activating all of Chrome")
    applescript.run('tell application "Google Chrome" to activate')

# Register the action with Talon
@mod.action_class
class UserActions:
    def focus_gmail_tab_action():
        """
        Runs an embedded AppleScript to find and focus a Gmail tab in Chrome.
        Handles success, failure (not found/not running), and errors via Talon notifications.
        """
        print("Talon action: focus_gmail_tab_action executing...") # For Talon log visibility
        try:
            # Returns the Gmail tab's title on success, or the string 'false'
            # (applescript.run returns strings, not Python bools).
            tab_title = applescript.run(APPLE_SCRIPT_FOCUS_GMAIL)

            if tab_title and tab_title != "false":
                focus_chrome_window(tab_title)
                print("Gmail tab focused successfully.")
                # Optional: Notify on success if you want visual feedback
                # app.notify("Gmail Tab Focus", "Tab focused successfully.")
            else:
                # Handle cases where script returned false (Chrome not running, no windows, or tab not found)
                print("Gmail tab not found or Chrome not running/ready.")
                app.notify("Gmail Tab Focus", "Gmail tab not found or Chrome not running/ready.")

        except Exception as e:
            # Catch errors propagated from AppleScript's 'on error' block
            # or other potential Python exceptions during execution.
            error_message = f"Error executing focus_gmail_tab script: {e}"
            print(error_message) # Log detailed error
            app.notify("Gmail Tab Focus Script Error", "Check Talon log for details.") # User-friendly notification
