# Reflexio Agent

Run a personal AI agent on a Mac or Linux computer. Chat from the desktop,
a browser or a paired phone. The host keeps your conversations, tasks, skills
and memory. Your chosen model provider receives your messages and relevant
context, including material retrieved from files and previous chats.

This guide follows `main`. [Released apps](https://github.com/ReflexioAI/reflexio-agent/releases)
can trail the source checkout.

[Optional packages](docs/architecture/capability-packages.md) can add views,
languages and reusable skills. See the [seven-phase plan](docs/roadmap/composable-personal-agent.md)
for architectural boundaries and acceptance checks.

## Install

**Mac app (Apple silicon)** · Open the [disk image](https://github.com/ReflexioAI/reflexio-agent/releases),
drag **Reflexio Agent** to **Applications**, eject the image and open the app.
It connects to a running service or starts one locally. Closing the window
leaves it running. Use the menu bar icon to reopen or quit.
To open Reflexio automatically when you sign in to your Mac, turn on
**Settings → General → Start at login**.

**iPhone** · Invited testers can [install and update with TestFlight](ios/README.md#testflight)
without connecting the phone to a Mac. The host still supplies the shared interface.

**Mac or Linux terminal** · With Git installed, run

```sh
git clone https://github.com/ReflexioAI/reflexio-agent.git
cd reflexio-agent
./install.sh
```

Keep the checkout in place. Open a new terminal and start the service.

```sh
reflexio-agent service start --local-only
```

Leave the terminal open. Use the full **Open on this computer** link,
including the code after `#`, or run `reflexio-agent desktop` in a second
terminal. To try the interface offline, add `--demo` to the service command.

![One service for desktop and browser chat](docs/images/open-chat.webp)

## First chat

On the computer running Reflexio, select **Choose provider** in the empty chat.
Choose your account type and sign in or save your API key. Reflexio returns
to chat automatically. Already connected? Just type your first message.
You can also select **What can you help me with?** to try an editable example.

**Automatic** action review is the default. Reflexio checks permissions
locally and can send your request and proposed action details to your AI
provider for review. Those details can include file paths or text to edit.
On the host, use **Settings → General → Action review** to ask before acting
or limit the agent to reads. [How review works](docs/permission-judge.md#rollout)

For help with permissions and preferences, choose **Set up Reflexio** in
the first chat or type `/setup` later. Pick a feature to see what it needs.
You can skip every optional step. [Set up features in chat](docs/chat.md#settings-from-chat)

For a private first chat, choose [Set up local AI](docs/configuration.md#local-or-self-hosted-models).
Review the suggested model and download size. Reflexio tests the model before
switching. You can also connect your own HTTPS server. No model or chat
runtime ships with Reflexio.

On iPhone, connect to the same computer. Your phone uses its AI account.
If prompted for a passkey, open Reflexio in the desktop app or a local browser
on the computer running the agent. Choose **Settings → Devices → Create passkey**,
then connect on your phone.
For local Wi-Fi, scan the pairing QR code from Devices.

You can [change providers](docs/configuration.md#choose-how-to-pay-for-the-model)
in **Settings → AI providers** or use `/model` to change the model for one
message or conversation.

On Mac, use [Companion](docs/chat.md#mac-companion) for voice control or
**Search → Floating chat** to type or share a window.

> **Sharing** gives another device access to chat history. Use a trusted private
> network. The default LAN connection uses unencrypted HTTP. Follow the
> [pairing guide](docs/chat.md#open-the-same-agent-on-a-phone-or-another-laptop)
> to enable sharing and manage access.

## Update an installation

Finish running tasks and [back up the
entire profile](docs/configuration.md#profile-storage) before upgrading.

**Installed Mac app** · Reflexio checks for a new stable release shortly after
launch and every six hours while running. Review the release notes, download
the update or choose **Remind Me Later** to silence that version for 24 hours.
Use **Reflexio Agent → Check for Updates** anytime, even if you've turned off
**Settings → General → Automatic updates**. The CLI updates separately.

**From a terminal on the Mac** · With the app already running its bundled
server, run this as the signed-in Mac user. The screen can stay locked.

```sh
"/Applications/Reflexio Agent.app/Contents/MacOS/Reflexio Agent" --update-and-restart
```

This requests the latest stable update for both the app and its bundled
server. Remote access will briefly disconnect during restart. Keep another
way to reach the Mac until you verify it reopened. Exit zero means the app
is current or accepted the restart. Check the installed version afterward
with `defaults read "/Applications/Reflexio Agent.app/Contents/Info" CFBundleShortVersionString`.
If the service is busy, retry when it finishes. If administrator approval
is required, use the app menu. A separately started service or CLI needs
its own update. Older versions need a menu update before this command works.

If the Mac app says it can't verify your copy or requires a manual update,
choose **Download Installer** or get the latest
[Mac disk image](https://github.com/ReflexioAI/reflexio-agent/releases/latest).
Quit Reflexio, open the disk image and drag **Reflexio Agent** into
**Applications**. Choose **Replace** and reopen the app. Your chats and
settings live outside the app. Leave the files inside the app alone.

**Source checkout** · Quit older clients, stop the service and from the original checkout run

```sh
git fetch origin
git switch main
git pull --ff-only origin main
./install.sh
```

Restart the service with the same sharing options. Use the newly printed links.

## Guides

| I want to… | Start here |
| --- | --- |
| Use files, speech or a second device | [Chat](docs/chat.md) · [Mac Companion](docs/chat.md#mac-companion) · [iPhone](ios/README.md) |
| Plan work or organize documents | [Tasks](docs/workspace.md#tasks) · [Files](docs/workspace.md#files) · [Notes](docs/workspace.md#notes) · [Calendars](docs/configuration.md#calendar-availability) |
| Control what the agent can use | [Host commands and Chrome](docs/tools-and-memory.md#approved-commands-on-the-service-computer) · [Personal data](docs/chat.md#personal-data) · [Gmail](docs/chat.md#gmail) |
| Delegate a code change | [Codex assignments and patch review](docs/tools-and-memory.md#assign-a-code-change-to-codex) |
| Customize behavior | [Instructions](docs/configuration.md#personal-instructions) · [Learning and recovery](docs/learning.md) · [Optional pages](docs/workspace.md#optional-pages) |
| Update or recover a profile | [Updates](#update-an-installation) · [Backup and migration](docs/configuration.md#profile-storage) |
| Find code and tests | [Repository map](docs/design.md#repository-map) · [Development](docs/development.md) · [Agent instructions](AGENTS.md) |
| Make a design decision | [Design guide](docs/design.md) · [UI conventions](docs/ui-conventions.md) · [Permission Judge](docs/permission-judge.md) |
