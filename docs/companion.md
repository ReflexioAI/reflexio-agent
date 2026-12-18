# Companion on Mac

## Start a voice chat from another app

Keep Reflexio Desktop running and connected to your local agent. Press **⌘⇧K**
(Command–Shift–K) from any app. Confirm **Start voice chat** the first time
and allow microphone access. Future presses start listening immediately.
Wait for the gold ring, then speak. Pause for about a second to send.
Replies play aloud when a matching local system voice is available.

Follow-ups stay in this conversation. Press **⌘⇧K** again, click the floating
icon, or say “End voice” to stop. Your next launch starts a fresh conversation.
Previous conversations stay in Sessions. Stopping ends listening and playback.
It leaves work already in progress running.

Change or remove **New voice chat** in **Settings → Keyboard shortcuts → Voice**.
If the shortcut is unavailable, choose a different combination. Finish any
unsent new-chat draft, recording, attachment or screen share before starting.
Text drafts in existing sessions stay with those sessions. Leave full screen
in Reflexio first.

## Continue the current chat

Use **⌘⇧Space** for ordinary dictation or open Companion for hands-free follow-ups.

In the Mac desktop app, open a local chat and choose **Companion** in the sidebar.
**⌘⇧J** toggles the panel from another app when the shortcut is available.
Leave full screen first. Drag the top bar to reposition the panel. The diagonal
arrow restores the full chat and keeps your draft. Leaving the panel ends voice and window sharing. Ordinary text tasks can continue.

- **Share window.** Pick one supported Mac window, check the title and choose
  **Share**. Ask “Where is the search field? Point to it.” A blue pointer can
  appear over the window for up to eight seconds. It never moves your mouse.
  Use **Pause** to keep the selection or **Stop sharing** to discard it.
  After a move, resize or title change, stop and select the window again.
- **Voice chat.** Start with an empty draft, confirm and speak in short turns.
  A floating Reflexio icon replaces the chat while you speak. A slowly pulsing
  gold ring means listening, a rotating violet ring means working, and a mint
  pulse means speaking. Reduced motion keeps the colors without animation.
  Pause for about a second to submit a turn. Wait for gold before speaking again.
  Say “End voice”, click the icon, or use **⌘⇧J** to end voice chat. Stopping
  voice input does not cancel work already underway. Approvals and dialogs
  bring the panel back. If you started with a shared window, the preview stays
  visible in the panel.
  With a matching local system voice, replies play aloud. Speaking again
  interrupts playback. During a task the next utterance redirects it.
  Use headphones to avoid feedback. **End voice** discards unfinished audio.
  To review text before sending, use ordinary dictation instead.
- **Dictate or type.** Click the microphone to dictate for review. In the
  focused panel, **⌘D** starts and finishes dictation. With an empty composer
  and no task running, the second press sends the transcript. With a draft or
  an attachment, it leaves the transcript for review.
- **Show a detail.** Choose **Select area**, drag around the relevant part of
  the screen, then ask “Where is Apply? Point to it.” Escape cancels selection.
  Review the preview before sending. Click a marked image to resize it. A
  marker estimates a position in that image and never triggers a click.
- **Ask for an action.** Try “Open Calculator.” Supported apps, website rules
  and approval prompts work as in full chat. Screen Recording can be needed
  for capture. Accessibility is a separate permission for controlling apps.
- **Change direction.** Type a correction and choose **Redirect** during an
  active chat turn. Use up to 2,000 characters. A correction takes effect at
  the next model decision. An action already underway may finish. Use **Stop**
  or press **Escape twice** in the focused panel to cancel the run.
  Check what happened before repeating a request.

## Use the mouse and keyboard

Ask for the app and the result you want. For example, “Bring TextEdit
forward, click in my scratch document, select all with Command+A and type
Café. Check the text without saving.” In a drawing app, try “Drag the
orange square to the center of the blue box and check where it landed.”

For mouse-only navigation, start voice chat without sharing a window and
say “Click TextEdit in the Dock and check that it opened.” The app needs
a unique icon in the Dock. Reflexio can try to reveal a hidden Dock.

To drag a file between windows, keep the file and the destination visible
at the same time. For example, say “Drag Mouse checks.png from Finder
to the bottom of my open test page and check that the image appears.”
This uses a direct left-button drag. If the windows overlap at either
point or the view changes, the agent may need new screenshots. Check
the destination before repeating a drop.

Reflexio can use accessibility controls or work from a screenshot. Visual
input needs Accessibility and Screen Recording. Keep the target window
visible and the intended field focused. The pointer can move on your Mac.
Use **Stop** to cancel. If you take over, the window changes or an app stops
responding, check what happened before asking Reflexio to continue.

For example, ask “Right-click the card and choose Duplicate if you can see
it,” or “Option-drag the shape around the red area.” Reflexio can hover,
hold for up to two seconds, click up to three times, drag through waypoints,
and scroll horizontally, vertically or diagonally. Clicks and drags can use
the left, right or middle button. Pointer actions can include Shift, Control,
Option and Command.

A two-finger secondary click maps to right-click. Two-finger panning maps to
pixel scrolling. Pinch, rotation, pressure, inertial flicks and system gestures
aren’t simulated. Ask for the app’s zoom controls instead. A native context
menu can appear outside the captured window. If Reflexio can’t see it,
choose the item yourself.

A shared window is optional. When sharing, native actions stay in that
window. A blue guidance marker only shows a location. Asking for a click
is a separate instruction.

### Following changes in a shared window

Try “Click Save once, watch for four seconds and read me the receipt.”
Reflexio can watch for up to five seconds at a time. It samples the window
locally and compares changed views in one model request. Very brief changes
or a busy animation can hide a result. Ask it to check the saved item if
the confirmation was unclear.

For a task like “Drag these three cards to the numbered slots,” Reflexio
can group up to four independent clicks or drags. It waits for a visible
response at each target before moving on. It can stop partway through if
the app does not respond or another control moves or becomes covered.
Take over with your mouse or keyboard outside the panel to
interrupt. Check what already happened before asking it to continue.

## What gets shared

Opening the panel starts no recording. macOS writes the selected region to a
temporary directory. The desktop app removes that directory after reading the
file. Sending a selection uses the normal attachment path. Your configured
provider receives the image and the chat retains it. Recent images can be
reused in later turns and reviewed by automatic notes if enabled. Crop out
private details. Computer Use can separately inspect supported windows during
an approved task.

Live sharing requires Accessibility and Screen Recording on the local Mac.
It includes supported Computer Use windows with unambiguous titles and bounds,
excluding blocked apps and WeChat. Each main chat decision can send the
current view to your configured model. After watching for changes, it can
also send up to four recent views from that interval. The live images
are not saved as chat attachments. Replies, transcripts and tool results
can still contain what the model saw. Microphone audio is transcribed locally.
Pausing ends voice and interrupts the shared run. It cannot recall a request
already sent or undo an action. Other tools retain their usual permissions.

## A self-addressed draft by voice

Connect Chrome under **Settings → Browser**. Use a signed-in English Gmail
account in the first account slot. Allow mail.google.com for this task if
prompted. Start **Voice chat** without sharing a window. Keep the Chrome task
tab selected. Wait for the gold ring between instructions.

1. “Open Chrome and go to Gmail. Compose a new email.”
2. “Address it to myself. The subject is Trip checklist. The body is Pack a raincoat.”
3. “Add two more sentences. Bring a map. Charge the camera.”
4. Review the recipient, subject and text on screen. To send, say “Send the email.”
   as a separate command. Check Sent if Gmail doesn't confirm.

Say “Exit Gmail mode” to return to regular voice chat or choose **End voice**.
Neither action discards a draft. Ending the mode releases voice control of that
draft. Finish it in Gmail if you want to make manual changes.


This mode replaces the body, including any signature, and supports plain
text addressed to yourself. A separate spoken command is required to send.
For other recipients, use [Gmail draft cards](gmail.md).

A local `voice-gmail` skill can guide subject style or wording. The host
verifies the account and draft before applying changes.
