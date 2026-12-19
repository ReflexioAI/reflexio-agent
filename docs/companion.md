# Companion on Mac

## Start a voice chat from another app

Keep Reflexio Desktop running and connected to your local agent. Press **⌘⇧K**
(Command–Shift–K) from any app. Confirm **Start voice chat** the first time
and allow microphone access. Future presses start listening immediately.
Wait for the quiet line of dots, then speak. Pause for about a second to send.
You can read the conversation while Reflexio replies aloud.

Follow-ups stay in this conversation. Press **⌘⇧K** again, click the
waveform, or say “End voice” to stop. Your next launch starts a fresh conversation.
Previous conversations stay in Sessions. Stopping ends listening and playback.
It leaves work already in progress running.

Change or remove **New voice chat** in **Settings → Keyboard shortcuts → Voice**.
If the shortcut is unavailable, choose a different combination. Finish any
unsent new-chat draft, recording, attachment or screen share before starting.
Text drafts in existing sessions stay with those sessions.

## Control Mac apps by voice in the current chat

Choose **Companion** in a local chat or press **⌘⇧J**. Finish any draft,
recording or task first. Allow microphone access if prompted. When you
see the line of dots at the top of chat, try “Open Calculator
and multiply 19 by 42. Read me the result.”

- The waveform uses the chat text color when you speak and the gold accent
  when Reflexio replies aloud. Both colors follow your theme. The dots stay
  still between voices. Two pause bars mean the microphone is temporarily
  off, for example during an approval. Screen readers announce who is speaking.
  Reduced motion keeps the colors without animation.
- You can pause to think. Companion starts transcribing during a pause and
  keeps listening. It normally waits about 1.6 seconds of silence, or about
  3.2 seconds after words like “and” or “because”. Resume within that time
  to continue the same message. A lone “um” or “and” won't send a message.
- Speak again to interrupt playback or correct a running task. Actions use
  native Mac controls, including inside browsers. The microphone pauses for
  app approval. macOS can also require Accessibility and Screen Recording.
  Your app blocks and permission choices still apply.
- Popups and the agent switcher pause the microphone. Close them to resume
  automatically. Repeat anything interrupted by a popup. If transcription
  or a task fails, you can speak again without restarting Companion.
  Reflexio never resubmits a failed request on its own.
- To help with unusual names, add them to **Settings → Voice → Personal
  vocabulary**. Companion uses the [same model and cleanup as chat
  dictation](chat.md#model-effort-and-dictation).
- **Click the message box to type.** The microphone and speech stop and
  the conversation stays in place. You can also click the waveform, press
  Escape or **⌘⇧J**, or say “Return to chat” or “End voice”. Hiding or
  minimizing the window ends voice. Choose **Stop** to cancel a running task.

With an English or Chinese interface, automatic replies default to Kokoro,
the host's local English–Mandarin neural voice. First use can download the
[voice pack](chat.md#read-replies-aloud). Choose **Device voice** in
**Settings → Voice** to prefer the system voice. Other interface languages
prefer a matching system voice. If the preferred voice can't start, Companion
tries the other local option. Automatic replies never use ElevenLabs.
If playback fails, the reply remains in chat. Use the speaker beneath it
to try again with your **Settings → Voice** choice.

## Floating chat and window sharing

Choose **Search → Floating chat** to type in a compact panel, share a window
or point to a screenshot. Opening this panel leaves the microphone off.
Drag the top bar to move it. The diagonal arrow restores the full chat and
keeps your draft. Leaving the panel ends voice and window sharing. Ordinary
text tasks can continue. Use **⌘⇧Space** for ordinary dictation.

- **Share window.** Pick one supported Mac window, check the title and choose
  **Share**. Ask “Where is the search field? Point to it.” A blue pointer can
  appear over the window for up to eight seconds. It never moves your mouse.
  Use **Pause** to keep the selection or **Stop sharing** to discard it.
  After a move, resize or title change, stop and select the window again.
- **Voice chat.** Start with an empty draft, confirm and speak in short turns.
  The waveform and transcript stay in the panel. Pause for about a second
  to submit a turn. Say “End voice”, click the waveform, or use **⌘⇧J** to end
  voice chat. Stopping voice input leaves work already underway running. If
  you started with a shared window, the preview stays visible in the panel.
  Speaking again interrupts playback. During a task the next utterance redirects it.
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

In Floating chat, a shared window is optional. When sharing, native actions stay in that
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

Companion starts the microphone on entry. Audio is transcribed locally and
the transcript goes to your configured AI provider. When controlling an app,
the model can receive window contents and screenshots. After a click or drag
it can watch the target for up to five seconds and receive up to four earlier
changed views. This does not start an ongoing window share.

Opening **Floating chat** starts no recording. macOS writes the selected region to a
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
Opening the agent switcher or losing the shared window pauses sharing and
mutes voice input until you explicitly **Resume** sharing. Selecting **Pause**
yourself ends voice and interrupts the shared run. It cannot recall a request
already sent or undo an action. Other tools retain their usual permissions.

## A self-addressed draft by voice

Connect Chrome under **Settings → Browser**. Use a signed-in English Gmail
account in the first account slot. Allow mail.google.com for this task if
prompted. Use **⌘⇧K** or start **Voice chat** in **Floating chat** without
sharing a window. Keep the Chrome task
tab selected. Wait for each action to finish before speaking again.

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
