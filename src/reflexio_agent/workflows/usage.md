workflow(either name or inline steps) runs an ordered list of step instructions.
Inline workflows run in a disposable copy of the workspace. Call workflow matches via workflow(name).
Saved workflows may instead contain a JSON list of {"code":"...","expect":{"ok":true}}
steps. Each uses the same Python runtime. previous is the preceding result or None.
Expected fields must match exactly before the result is saved in the local session.
Keep checkpoints compact and omit private source content. Only on a request to resume,
use workflow(name,resume=true) to continue from the latest verified step of that version.
