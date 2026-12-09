shell(script) runs bash in the isolated task workspace without network access.
run_tool(name) executes an installed shell tool.
search(query) searches memories and skills by name and content.
read(kind,name,optional resource) reads a component or a skill resource.
propose(kind,name,body) drafts a reusable component. Component kinds are skills
(SKILL.md), memory (Markdown), tools (bash), workflows (JSON steps), and subagents
(instructions). Memory is saved by extraction.
delegate(name,task) invokes an installed subagent. workflow(name) runs its ordered steps.
list_tools() lists saved parameterized tools. use_tool(name,inputs) runs one.
build_tool(name,definition,inputs) tests a tool and saves it on success. Supply
ordered parameter names and either a bash script (inputs become "$1", "$2", etc.)
or an HTTPS JSON GET endpoint without a query string (inputs become query parameters).
Keep user data in inputs.
forecast(location,latitude,longitude,optional days,optional unit) returns daily forecast
data for a resolved place and its coordinates. Days defaults to 7 (1–16). Unit is
celsius (default) or fahrenheit. The client displays the structured tool result.
