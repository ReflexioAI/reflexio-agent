shell(script) runs bash in the isolated task workspace without network access.
run_tool(name) executes an installed shell tool.
search(query) searches memories and skills by name and content. Search for relevant saved
facts or preferences before asking the user to repeat information they may have saved.
read(kind,name,optional resource) reads a component or a skill resource.
propose(kind,name,body) drafts a reusable component. Component kinds are skills
(SKILL.md), memory (Markdown), tools (bash), workflows (JSON steps), and subagents
(instructions). Memory is saved by extraction.
delegate(task, either name or inline instructions) runs a subagent.
workflow(either name or inline steps) runs an ordered list of step instructions.
Inline subagents and workflows work in a disposable copy of the current workspace.
list_tools() lists saved and current-turn parameterized tools. use_tool(name,inputs)
runs one. build_tool(name,definition,inputs) runs a temporary tool and keeps its
definition available through the current turn. Use save_tool(name) to keep a
successfully tested temporary tool when the user asks to retain it. Supply
ordered parameter names and either a bash script (inputs become "$1", "$2", etc.)
or an HTTPS JSON GET endpoint without a query string (inputs become query parameters).
Temporary shell tools operate on a disposable copy of the workspace. Use shell
when the user wants files to remain in the conversation workspace. Keep user data
in inputs. JSON connector calls accept an optional label to identify their result.
