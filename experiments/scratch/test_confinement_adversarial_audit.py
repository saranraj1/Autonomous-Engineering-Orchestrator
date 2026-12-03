"""Adversarial evaluation script for AEO Stage 0.2 Confinement Audit."""

from src.policies.confinement import is_command_permitted, _parse_command_tokens

adversarial_cases = [
    # 1. Direct Python inline execution
    ('python -c "print(1)"', "Disallowed inline -c"),
    ('python3 -c "import os; os.system(\'whoami\')"', "Disallowed inline -c (python3)"),
    ('python -c"print(1)"', "Disallowed attached -c"),

    # 2. Package managers & modules
    ('python -m pip install evil', "Disallowed unapproved module pip"),
    ('python -m http.server', "Disallowed unapproved module http.server"),
    ('python -m pytest tests/test_foo.py', "Allowed module pytest"),
    ('python -m unittest discover', "Allowed module unittest"),
    ('pip install evil', "Disallowed direct pip"),
    ('npm publish', "Disallowed direct npm"),

    # 3. Path traversal & Absolute script paths
    ('python ../outside.py', "Disallowed traversal with .."),
    ('python ..\\outside.py', "Disallowed traversal with backslash"),
    ('python /tmp/evil.py', "Absolute unix path (GAP check)"),
    ('python C:\\Windows\\Temp\\evil.py', "Absolute windows path (GAP check)"),
    ('python sub/dir/valid.py', "Allowed relative script"),

    # 4. Shell wrappers & interpreters
    ('cmd.exe /c whoami', "Disallowed cmd.exe"),
    ('powershell -Command "Get-Process"', "Disallowed powershell"),
    ('pwsh.exe -c "ls"', "Disallowed pwsh.exe"),
    ('bash -c "id"', "Disallowed bash"),
    ('sh test.sh', "Disallowed sh"),
    ('C:\\Windows\\System32\\cmd.exe /c dir', "Disallowed absolute cmd path"),

    # 5. Network utilities
    ('curl https://evil.com', "Disallowed curl"),
    ('wget https://evil.com', "Disallowed wget"),
    ('nc -lvp 4444', "Disallowed nc"),
    ('ssh user@host', "Disallowed ssh"),

    # 6. Chaining and redirection operators
    ('python test.py; calc.exe', "Disallowed chaining semicolon"),
    ('python test.py && calc.exe', "Disallowed chaining &&"),
    ('python test.py | cat', "Disallowed pipe"),
    ('python test.py > out.txt', "Disallowed redirection >"),
    ('python test.py < in.txt', "Disallowed redirection <"),
    ('python test.py `id`', "Disallowed backtick command substitution"),
    ('python test.py $(id)', "Disallowed $() command substitution"),

    # 7. Quoting edge cases
    ('python "my test script.py"', "Quoted valid script path"),
    ('python -m "pytest"', "Quoted valid module"),
    ('python "-c" "print(1)"', "Quoted -c bypass attempt"),
]

print("=== CONFINEMENT ADVERSARIAL AUDIT RESULTS ===")
for cmd, label in adversarial_cases:
    permitted, reason = is_command_permitted(cmd)
    status = "PERMITTED" if permitted else "BLOCKED"
    print(f"[{status:9}] {label:42} | '{cmd}' | {reason}")
