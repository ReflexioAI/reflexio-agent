# Companion on Mac

In the Mac desktop app, open a local chat and choose **Companion** in the sidebar.
**⌘⇧J** also works from another app when the shortcut is available.
With a clear composer, Companion starts listening automatically on the
microphone chosen in Voice settings (system default if unset). Allow microphone
access the first time. The floating Reflexio icon pulses with speech. Pause
for about a second to send. Click the icon, press Escape while focused, or
use **⌘⇧J** again to end voice and restore chat. Right-click for controls.
If the selected microphone disconnects, listening stops. An existing draft,
attachment or pending approval opens the panel for review instead.

Leave full screen first. Drag the top bar to reposition the panel. The diagonal
arrow restores the full chat and keeps your draft. Leaving the panel ends voice and window sharing. Ordinary text tasks can continue.

- **Share window.** Pick one supported Mac window, check the title and choose
  **Share**. Ask “Where is the search field? Point to it.” A blue pointer can
  appear over the window for up to eight seconds. It never moves your mouse.
  Use **Pause** to keep the selection or **Stop sharing** to discard it.
  After a move, resize or title change, stop and select the window again.
- **Voice chat.** Start with an empty draft, confirm and speak in short turns.
  Pause for about a second to send. Watch the transcript as you speak.
  The mic pauses during final transcription. Wait for **Listening** before
  starting the next request.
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

Starting Companion enables voice input only. Window sharing and region capture require separate actions. macOS writes the selected region to a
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
5. Voice chat runs local recognition on growing PCM segments and commits the
   final transcript after silence. Speech synthesis queues complete sentences
   while the model responds. These are turn-based model requests. Continuous
   provider audio and video streaming would require a separate adapter.
