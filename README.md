# Reflexio Agent

Reflexio is a personal AI agent you run on your Mac or Linux computer. Chat in the terminal, desktop app, or browser. It can remember your preferences and learn skills you can reuse in later conversations.

## Install

In a terminal with Git installed, run:

```sh
git clone https://github.com/ReflexioAI/reflexio-agent.git
cd reflexio-agent
./install.sh
```

The installer sets up Python and the dependencies. Keep the cloned folder in place and open a new terminal when installation finishes.

## Have your first conversation

Run `reflexio-agent`. On first launch, follow the prompts to connect an eligible ChatGPT plan, an OpenAI API key, or a Claude API key. You can change the connection later with `reflexio-agent setup`. To explore terminal chat before connecting an account, run `reflexio-agent chat --demo`.

Try asking, “I prefer vegetarian meals and have 20 minutes to cook. What could I make tonight?” Then ask for a shopping list. To see what Reflexio has remembered, type `/library`.

## Open desktop or web chat

After connecting your account, start the agent service:

```sh
reflexio-agent service start --local-only
```

Leave that terminal running. Open the **Open on this computer** link it prints for web chat, or run `reflexio-agent desktop` in another terminal for the desktop app. Open **Recents** to continue your conversation. You can drop an image into the chat or type `/` to browse commands and skills. Press Ctrl+C in the service terminal when you're done.

## Guides

- [Using chat](docs/chat.md) — desktop, pairing a phone, attachments, dictation, and read aloud
- [Accounts and configuration](docs/configuration.md) — provider sign-in, usage, and personal instructions
- [Tools, skills and memory](docs/tools-and-memory.md) — coding, browsing, and reviewing what Reflexio learns
- [Command-line reference](docs/cli.md) — commands, updates, and migration
- [Development](docs/development.md) — contributor setup, tests, coverage, and design
