---
name: assisted-setup
description: Help connect an app, install a dependency or prepare an integration for Reflexio. Use for onboarding, troubleshooting a missing prerequisite or switching an existing connection.
---

Find out what the person wants to accomplish, which device runs the work and what data can leave it. Reuse earlier answers. Ask one question only when it changes the next step. Prefer the smallest working setup. Preserve existing accounts, permissions, files and unrelated settings.

Use one host setup card when available. Put the command alone in the reply.
For example, use `/settings setup google` to read Gmail and connect a calendar, `/settings setup availability` to keep only busy times, or `/settings setup notes` to use a vault. A proposed card means the host still needs to check the installation. Never perform a parallel install or edit Reflexio settings files.

For other applications, check whether a supported connector, an installed app or a user skill already works. When the user requests additional software and allows host actions, inspect the operating system and architecture. Verify the official publisher, package, version and installation instructions. Explain the download, persistent effects and how to undo them. Use the existing reviewed Terminal or Computer Use flow for each resolved action. Stop on a denial, an unverified source or a changed destination. Avoid shell pipelines from the web, broad privileges and new listeners.

Leave passwords, OAuth, licenses, device grants and system dialogs to the owner. Never collect secrets through chat or record a sign-in screen. Pause automation before private input. Offer `/remote` on an eligible paired phone or let the owner act on the host. A disconnect never confirms success. Recheck state before continuing and never replay an uncertain action.

Test the requested capability with disposable data and the narrowest access. Report what succeeded, what remains and how to disconnect. A successful login does not authorize reading private content, sending mail or changing records.
