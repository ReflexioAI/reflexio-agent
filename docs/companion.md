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
excluding blocked apps and WeChat. Each main chat decision can send a fresh
image to your configured model, including after tool use. The live images
are not saved as chat attachments. Replies, transcripts and tool results
can still contain what the model saw. Microphone audio is transcribed locally.
Pausing ends voice and interrupts the shared run. It cannot recall a request
already sent or undo an action. Other tools retain their usual permissions.

## Design and tradeoffs

[Skydive's Mac controls](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac)
make it easy to alternate between describing a goal, pointing and intervening.
[OpenAI's engineering overview](https://openai.com/index/meet-skydive/) describes
overlapping screen and voice input with reasoning and actions. This explains
why copying the panel alone cannot deliver the same response time.

[Freefall's client](https://github.com/walidboulanouar/freefall/blob/main/app/Sources/FreefallClient/ClientSession.swift)
checks the age of the observed frame and whether the user has taken over.
Its [frame gate](https://github.com/walidboulanouar/freefall/blob/main/app/Sources/FreefallClient/FrameGate.swift)
uses a reduced luminance grid to catch small changes without uploading every
frame. [LocalDive's loop](https://github.com/EschatiaLabs/localdive/blob/main/src/localdive/agent/loop.py)
separates locating and showing a target from acting on it.

### Implemented

1. Electron registers the shortcut for the local Mac chat. It resizes the
   existing window so session identity, approvals, draft and Stop stay together.
2. The renderer stages a region like any other attachment. For a location
   question the model can return a pair of integer percentages. The chat
   validates the range and overlays the marker on the image. Computer Use
   continues to resolve its own current targets.
3. The host accepts corrections for a matching session and run. Only the
   primary model loop consumes the queue. It includes corrections arriving
   during tools in the next request. A correction received during inference
   discards the pending decision and spends another model call. The queue
   closes when the answer is accepted or only two calls remain, since the
   provider can spend a second call recovering a malformed response.
4. The local service binds a short-lived selection to a session. The panel
   polls about twice per second and receives PNGs only when the digest changes.
   A three-second heartbeat, window identity checks and physical input outside
   the panel guard capture. Computer Use checks the approved accessibility
   target and the decision image again before acting. Only the selected
   window is available through this tool. The floating pointer ignores clicks.
5. Voice chat runs local Whisper on growing PCM segments and commits the
   final transcript after silence. Speech synthesis queues complete sentences
   while the model responds. These are turn-based model requests. Continuous
   provider audio and video streaming would require a separate adapter.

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

This mode edits a new plain-text message. Setting the body replaces the whole
editor, including any automatic signature. It doesn't address other contacts
or apply rich formatting. Local transcription sends the spoken instructions to
chat. The model extracts edits without receiving the inbox. A fixed controller
uses Gmail's Compose, recipient, subject, body and Send controls in paired
Chrome. It checks the same editor, account and draft before sending. The model
cannot choose Send. The normal email tool and draft cards are unchanged.

Personal instructions and standing rules apply when interpreting speech. To
customize dictation, create a local skill named `voice-gmail`. For example, ask
the skill to use sentence case for subjects. The host still controls the
recipient and the separate final send command.

For a correction such as “Replace raincoat with umbrella”, the task tab keeps
the last verified dictated subject and body in memory. Only the matching voice
session can supply those fields to the parser. The controller compares the
visible draft again before applying an edit.
