# Principles

[Design guide](../design.md) · [Definitions](definitions.md) · [Derived guidance](guidance.md) · [Invariants](invariants.md)

A principle guides a choice even when the model, interface or storage changes.

## User sovereignty

People decide what Reflexio may do with their information and on their behalf.
Preserve their ability to understand, correct, revoke, recover and leave.
Respect deliberate erasure.

## Minimalism

Choose the simplest way to serve the user's purpose well over time. Count
the effort of setup, everyday use, maintenance and recovery across the whole
system, including work shifted to the user.

## Evidence

Match confidence to what can be checked. Make uncertainty visible and revise
decisions when observations or user corrections change what we know.

## Applying the principles

First rule out choices that violate the user's authority or a required
[invariant](invariants.md). Compare the remaining choices against the same
outcome. If the simpler option might shift work elsewhere, identify what
to measure before adopting it.

Before adding a principle, name a recurring tradeoff the existing ones cannot
resolve. If a recommendation follows from these principles under particular
conditions, put the reasoning in [derived guidance](guidance.md). Test it
against a case where those conditions change.
