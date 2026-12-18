# Reflexio Agent

Run a personal AI agent on a Mac or Linux computer. Chat from the desktop,
a browser or a paired phone. The host keeps your conversations, tasks, skills
and memory. Your chosen model provider receives your messages and relevant
context, including material retrieved from files and previous chats.

This guide follows `main`. [Released apps](https://github.com/ReflexioAI/reflexio-agent/releases)
can trail the source checkout.

## Install

**Mac app (Apple silicon)** · Open the [disk image](https://github.com/ReflexioAI/reflexio-agent/releases),
drag **Reflexio Agent** to **Applications**, eject the image and open the app.
It connects to a running service or starts one locally. Closing the window
leaves it running. Use the menu bar icon to reopen or quit.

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

1. On the host, open **Settings → AI providers**. Connect ChatGPT or choose
   **Add provider** for an [API key or subscription](docs/configuration.md#choose-how-to-pay-for-the-model).
2. Choose **New chat**. Try “I have 20 minutes to cook. Suggest a vegetarian
   dinner and make a shopping list.”
3. Use `/model` to change the model for one message or the conversation.

On Mac, choose **Companion** or press **⌘⇧J** to control Mac apps by voice
in the current chat. Click the floating icon or say “Return to chat” to
stop listening. **⌘⇧K** starts a new voice chat.

> **Sharing** gives another device access to chat history. Use a trusted private
> network. The default LAN connection uses unencrypted HTTP. Follow the
> [pairing guide](docs/chat.md#open-the-same-agent-on-a-phone-or-another-laptop)
> to enable sharing and manage access.

Open Reflexio on your registered Apple Watch and pilot Mac. If the numbers match, tap **Pair** on the Watch. The Watch icon in chat reopens the pop-up. [Watch and iPhone voice setup](docs/remote-voice.md)

## Guides

| I want to… | Start here |
| --- | --- |
| Use files, speech or a second device | [Chat](docs/chat.md) · [Mac Companion](docs/companion.md) · [iPhone](ios/README.md) |
| Plan work or organize documents | [Tasks](docs/workspace.md#tasks) · [Notes](docs/workspace.md#notes) · [Calendars](docs/configuration.md#calendar-availability) |
| Control what the agent can use | [Host commands and Chrome](docs/tools-and-memory.md#approved-commands-on-the-service-computer) · [Personal data](docs/chat.md#personal-data) · [Gmail](docs/gmail.md) |
| Customize behavior | [Instructions](docs/configuration.md#personal-instructions) · [Memory and skills](docs/tools-and-memory.md#learning-memories-and-skills) · [Optional pages](docs/workspace.md#optional-pages) |
| Update or recover a profile | [Updates](docs/cli.md#update-an-installation) · [Backup and migration](docs/configuration.md#profile-storage) |
| Contribute | [Design](docs/design.md) · [Development](docs/development.md) · [UI conventions](docs/ui-conventions.md) · [Agent instructions](AGENTS.md) |
