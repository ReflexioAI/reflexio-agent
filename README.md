# Reflexio Agent

Reflexio is a personal AI agent you run on your Mac or Linux computer. Start a conversation at your desk and pick it up on your phone.

## Highlights

- **An agent that learns your routines.** Tell Reflexio you cook vegetarian meals on weeknights. It can remember that the next time you ask for dinner ideas. Show it a routine, and it can propose a reusable skill for you to review.
- **Memories you can open and edit.** Your computer stores your conversations, skills, and memory notes. You can read and change those notes as Markdown files. When you use a cloud model, your chosen provider receives the messages and relevant context it needs to respond.
- **Tools that work where you do.** Reflexio can fill forms and click through web apps on sites you allow, run code in a local Docker workspace, and build a connector it can use again.
- **One conversation across devices.** Make a shopping list on your laptop, then open the same chat on your phone over your home Wi-Fi.

## Install

In a terminal with Git installed, run:

```sh
git clone https://github.com/ReflexioAI/reflexio-agent.git
cd reflexio-agent
./install.sh
```

The installer sets up Python and the dependencies. Keep the cloned folder in place and open a new terminal when installation finishes.

## Open desktop or web chat

Start the agent service on the computer where you installed Reflexio:

```sh
reflexio-agent service start
```

![One agent service on your computer supports both desktop and browser chat.](docs/images/open-chat.webp)

Leave that terminal running. Choose where to chat:

- **Desktop app:** Open a second terminal on the same computer and run `reflexio-agent desktop`. The app connects to the service automatically.
- **Web browser:** Copy the full URL printed beside **Open on this computer**, including the code after `#`. Paste it into your browser’s address bar on that computer and press Enter.

In the app or browser, open **Settings → AI provider accounts** and connect an eligible ChatGPT plan, an OpenAI API key, or a Claude API key. Start a new chat and try “I have 20 minutes to cook. Suggest a vegetarian dinner and make a shopping list.”

## Connect from a phone or another computer

![Use the host’s Same network address and six-digit Pair code to connect a phone.](docs/images/pair-device.webp)

1. Connect both devices to the same trusted private network, since pairing and chat use unencrypted HTTP. Keep the computer running the agent service awake.
2. On the other device, open a browser and enter the **Same network** URL printed in the service terminal.
3. Enter the six-digit **Pair code** from that terminal. Open **Recents** or **Pinned** to continue an existing chat.

To pair another desktop app or troubleshoot a missing **Same network** link, see the [connection guide](docs/chat.md#open-the-same-agent-on-a-phone-or-another-laptop). To stop the service, press Ctrl+C in its terminal.

## Guides

- [Using chat](docs/chat.md) — desktop, pairing a phone, attachments, dictation, and read aloud
- [Accounts and configuration](docs/configuration.md) — provider sign-in, usage, and personal instructions
- [Tools, skills and memory](docs/tools-and-memory.md) — coding, browsing, and reviewing what Reflexio learns
- [Command-line reference](docs/cli.md) — commands, updates, and migration
- [Development](docs/development.md) — contributor setup, tests, coverage, and design
