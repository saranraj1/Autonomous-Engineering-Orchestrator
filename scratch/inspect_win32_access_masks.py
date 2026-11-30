"""
Script to programmatically inspect and verify Windows NTFS access-mask constants,
SDDL strings, and icacls parameter conversions.
"""

import os
import subprocess
import tempfile
from pathlib import Path

# Win32 Standard & Specific Rights constants from winnt.h
WINNT_RIGHTS = [
    # Specific Rights for Files and Directories
    ("FILE_READ_DATA / FILE_LIST_DIRECTORY", 0x00000001, "File / Directory", "Read data from file or list directory contents"),
    ("FILE_WRITE_DATA / FILE_ADD_FILE", 0x00000002, "File / Directory", "Write data to file or add file to directory (WD)"),
    ("FILE_APPEND_DATA / FILE_ADD_SUBDIRECTORY", 0x00000004, "File / Directory", "Append data to file or add subdirectory (AD)"),
    ("FILE_READ_EA", 0x00000008, "File / Directory", "Read extended attributes"),
    ("FILE_WRITE_EA", 0x00000010, "File / Directory", "Write extended attributes"),
    ("FILE_EXECUTE / FILE_TRAVERSE", 0x00000020, "File / Directory", "Execute file or traverse directory"),
    ("FILE_DELETE_CHILD", 0x00000040, "Directory only", "Delete child files/directories even if object has no DELETE right (DC)"),
    ("FILE_READ_ATTRIBUTES", 0x00000080, "File / Directory", "Read basic file attributes"),
    ("FILE_WRITE_ATTRIBUTES", 0x00000100, "File / Directory", "Change basic file attributes"),
    # Standard Rights
    ("DELETE", 0x00010000, "All objects", "Delete the object directly (DE)"),
    ("READ_CONTROL", 0x00020000, "All objects", "Read security descriptor (excluding SACL)"),
    ("WRITE_DAC", 0x00040000, "All objects", "Modify discretionary access control list"),
    ("WRITE_OWNER", 0x00080000, "All objects", "Change object owner"),
    ("SYNCHRONIZE", 0x00100000, "All objects", "Use object for wait operations / synchronous I/O"),
    # Generic / Combined rights
    ("STANDARD_RIGHTS_REQUIRED", 0x000F0000, "All objects", "DELETE | READ_CONTROL | WRITE_DAC | WRITE_OWNER"),
    ("FILE_GENERIC_READ", 0x00120089, "File / Directory", "READ_CONTROL | SYNCHRONIZE | FILE_READ_DATA | FILE_READ_ATTRIBUTES | FILE_READ_EA"),
    ("FILE_GENERIC_WRITE", 0x00120116, "File / Directory", "READ_CONTROL | SYNCHRONIZE | FILE_WRITE_DATA | FILE_APPEND_DATA | FILE_WRITE_ATTRIBUTES | FILE_WRITE_EA"),
    ("FILE_GENERIC_EXECUTE", 0x001200A0, "File / Directory", "READ_CONTROL | SYNCHRONIZE | FILE_EXECUTE | FILE_READ_ATTRIBUTES"),
]

def dump_winnt_constants():
    print("=== Win32 Access Mask Constants (winnt.h) ===")
    print(f"{'Symbolic Name':<42} | {'Hex':<10} | {'Decimal':<10} | {'Target':<16} | Description")
    print("-" * 115)
    for name, hex_val, target, desc in WINNT_RIGHTS:
        print(f"{name:<42} | 0x{hex_val:08X} | {hex_val:<10} | {target:<16} | {desc}")

def inspect_icacls_mask(param_str: str) -> dict:
    """Applies an icacls parameter string to a temp directory and extracts the exact numeric access mask from PowerShell."""
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "test_dir"
        p.mkdir()
        try:
            # Apply icacls
            cmd = ["icacls", str(p), "/deny", f"*S-1-1-0:{param_str}"]
            res = subprocess.run(cmd, capture_output=True, text=True)
            
            # Query via PowerShell Get-Acl
            ps_cmd = f"""
$acl = Get-Acl -LiteralPath '{p}'
foreach ($access in $acl.Access) {{
    if ($access.IdentityReference.Value -match 'Everyone|S-1-1-0') {{
        [PSCustomObject]@{{
            Param = '{param_str}'
            AccessControlType = $access.AccessControlType.ToString()
            FileSystemRights = $access.FileSystemRights.ToString()
            RightsInt = [int]$access.FileSystemRights
            RightsHex = '0x{{0:X8}}' -f [int]$access.FileSystemRights
            InheritanceFlags = $access.InheritanceFlags.ToString()
            PropagationFlags = $access.PropagationFlags.ToString()
        }} | ConvertTo-Json -Compress
    }}
}}
"""
            ps_res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True)
            return {
                "param": param_str,
                "icacls_out": res.stdout.strip(),
                "ps_out": ps_res.stdout.strip(),
            }
        finally:
            # Always remove deny ACE before directory deletion
            subprocess.run(["icacls", str(p), "/remove:d", "*S-1-1-0"], capture_output=True, text=True)

if __name__ == "__main__":
    dump_winnt_constants()
    print("\n=== Testing icacls Parameters to Access Mask Mapping ===")
    test_params = [
        "(WD)",
        "(AD)",
        "(DE)",
        "(DC)",
        "(WD,AD,DE,DC)",
        "(OI)(CI)(WD,AD,DE,DC)",
        "(W,D)",
        "(OI)(CI)(W,D)",
        "(M)",
        "(OI)(CI)(M)",
        "(N)",
        "(OI)(CI)(N)",
    ]
    for param in test_params:
        res = inspect_icacls_mask(param)
        print(f"Param: {param:<25} -> {res['ps_out']}")
