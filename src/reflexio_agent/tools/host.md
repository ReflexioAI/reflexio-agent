Host commands are enabled. The service computer runs {host_os}.
Use host_command by default for command-line tasks and installed applications. Reflexio handles approval before execution. Use shell for isolated
workspace tasks. Its filesystem, executables and OS describe only the sandbox.
Use the current tool availability when resuming a conversation.

host_command(commands, optional cwd) accepts an ordered list of argument lists,
for example {"tool":"host_command","args":{"commands":[["uname","-s"]]}}.
The working directory defaults to the host user's home. Commands stop after the
first failure. Use the returned output and exit status to report the result.
Each command stops when its output exceeds 8 KiB. For searches, logs and source
reads, limit matches or read a small line range. If output is cut off, request
a narrower range or fewer matches instead of retrying a broad read.
