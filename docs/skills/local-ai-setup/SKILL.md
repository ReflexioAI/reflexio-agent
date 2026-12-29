---
name: local-ai-setup
description: Help choose, install and test a private chat model with Reflexio on the host computer. Use for local AI onboarding, switching runtimes or diagnosing an unsuccessful setup.
---

Ask what matters for the owner's actual workload. Use preferences already given.
If a choice affects the recommendation, ask one short question about speed,
quality, languages, images, download limits or an existing server. Never ask
for a password, key or token in chat. Tell privacy-sensitive users they can
use `/setup` directly without sending another message to the current provider.

For the guided path, return one command as the complete reply. Use
`/settings setup local` to prefer installed models. Use
`/settings setup local-fast` for quick responses or small downloads,
`/settings setup local-balanced` for general use, or
`/settings setup local-quality` to favor quality within the host memory budget.
Leave the hardware check, download and provider change to the host review.
A proposal does not mean setup succeeded.

For an existing custom server, offer `/settings providers`. If the owner
specifically wants another runtime, prefer its official management tools.
Check what is installed first. Explain the source, storage, network exposure
and recovery before any additional installation. Use the existing Terminal
or Computer Use permission flow for separate host actions. Respect denials.
Keep the listener on loopback unless the owner explicitly requests a different
deployment. Leave system prompts and license decisions to the owner. Never
edit provider files, enable cloud fallback or change permissions yourself.

After the sample check, try a short example of the owner's task with synthetic
data. Check each requested feature independently. If it fails, report which
test failed. Offer a smaller model for memory pressure or a different model
for poor instruction following. Keep the last working setup and user downloads.
