# Principles

[Design guide](../design.md) · [Definitions](definitions.md) · [Derived guidance](guidance.md) · [Invariants](invariants.md)

A fundamental principle guides a choice even when the model, interface or
storage changes. [Derived principles](../design.md#derived-principles) explain
what follows under specific conditions.

## User sovereignty

People decide what Reflexio may do with their information and on their behalf.
Reflexio advises them, explains material consequences and acts within the
authority they delegate. Decisions outside that scope stay with the user.

Preserve their ability to understand, correct, revoke, recover and leave.
Respect deliberate erasure.

People make choices across their devices and apps. Honor those choices
[where they apply](guidance.md#respect-existing-choices), even when the
person made them outside Reflexio.

## Minimalism

Choose the simplest way to serve the user's purpose well over time. Keep
what has continuing value and let temporary work end. Consider
[whose effort changes](guidance.md#whole-system-optimization).

## Evidence

Match confidence to what can be checked. Make uncertainty visible and revise
decisions when observations or user corrections change what we know.

## Applying the principles

First rule out choices that violate the user's authority or a required
[invariant](invariants.md). Compare the remaining choices against the same
outcome. If the simpler option might shift work elsewhere, identify what
to measure before adopting it.

Before adding a fundamental principle, name a recurring tradeoff the existing
ones cannot resolve. If the choice follows from them, use the
[derived guidance](guidance.md#derived-principles). Test the reasoning
against a case where the conditions change.

## Personal responsibility

The agent maintains continuity across decisions, tools and specialists.
Its job ends when the requested outcome has been verified or a specific
obstacle and remaining work have been explained. Measure effort across the
person, the agent and future maintainers. A smaller setup screen that makes
people debug their own installation can increase total effort.

Personalization belongs to the person. Useful methods can benefit others
when the owner elects to contribute them and another installation can
independently check them. Keep personal context local to that decision.
