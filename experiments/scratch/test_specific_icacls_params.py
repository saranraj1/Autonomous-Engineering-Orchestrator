"""
Test exact icacls specific rights parameters and their mapped access masks.
"""

import subprocess
import tempfile
from pathlib import Path

def test_param(param_str):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "test"
        p.mkdir()
        try:
            cmd = ["icacls", str(p), "/deny", f"*S-1-1-0:{param_str}"]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print(f"FAILED for {param_str}: {res.stderr.strip()}")
                return
            
            ps_cmd = f"""
$acl = Get-Acl -LiteralPath '{p}'
foreach ($access in $acl.Access) {{
    if ($access.IdentityReference.Value -match 'Everyone|S-1-1-0') {{
        $mask = [int]$access.FileSystemRights
        'Hex: 0x{{0:X8}}, Int: {{1}}, Rights: {{2}}' -f $mask, $mask, $access.FileSystemRights.ToString()
    }}
}}
"""
            ps = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True)
            print(f"Param {param_str:<30} -> {ps.stdout.strip()}")
        finally:
            subprocess.run(["icacls", str(p), "/remove:d", "*S-1-1-0"], capture_output=True, text=True)

if __name__ == "__main__":
    params = [
        "(WD)",
        "(AD)",
        "(DE)",
        "(DC)",
        "(WA)",
        "(WD,AD,DE,DC)",
        "(WD,AD,DE,DC,WA)",
        "(OI)(CI)(WD,AD,DE,DC)",
        "(OI)(CI)(WD,AD,DE,DC,WA)",
        "(W,D)",
        "(OI)(CI)(W,D)",
    ]
    for p in params:
        test_param(p)
