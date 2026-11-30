import os, subprocess

env = os.environ.copy()
env["GIT_CONFIG_NOSYSTEM"] = "1"
env["GIT_CONFIG_GLOBAL"] = os.devnull
env["GIT_TERMINAL_PROMPT"] = "0"
env["GIT_ASKPASS"] = "echo"
env["GIT_SSH_COMMAND"] = "false"
env["GIT_CONFIG_PARAMETERS"] = "'core.hooksPath=/dev/null'"
env["GIT_PAGER"] = "cat"
env["GIT_EDITOR"] = "true"
env["GIT_EXTERNAL_DIFF"] = ""
res = subprocess.run(["git", "status", "--short"], env=env, capture_output=True, text=True)
print("Exit:", res.returncode, "Stderr:", res.stderr.strip(), "Success:", res.returncode == 0)
