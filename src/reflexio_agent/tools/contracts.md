run_tool(name,inputs) runs a tool with named inputs. Examples:
{"tool":"run_tool","args":{"name":"bash","inputs":{"script":"ls"}}} runs in the task workspace without network access.
run_tool(name="python",inputs={"code":"result = 2+2"}) runs Python 3.12 in an empty offline sandbox (25 seconds).
Use for computation or combining reads. Assign a compact JSON value to result (16 KiB, no print).
Use only available read operations inside call(), up to 16 times. A failed call stops the program.
