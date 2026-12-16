# Companion on Mac

In the Mac desktop app, open a local chat and choose **Companion** in the sidebar.
**⌘⇧J** toggles the panel from another app when the shortcut is available.
Leave full screen first. Drag the title to reposition the panel. The diagonal
arrow restores the full chat and keeps your draft. Leaving the panel lets work continue.

- **Ask by voice or text.** Click the microphone to dictate for review. In the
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

### Future work

1. Add explicit sharing for one window with a persistent sharing indicator
   and immediate pause. Track window identity, frame age and physical input.
   Test switching windows, resizing, screen lock and user takeover before
   enabling actions based on a stream.
2. Evaluate a streaming provider adapter with cancellable audio and incremental
   frames. Measure time to first useful guidance, stale actions and stop latency.
   Keep partial speech tentative until the user finishes the request.
