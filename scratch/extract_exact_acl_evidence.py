"""
AEO Stage 0.6.4: Detailed Windows ACL Extraction and Evidence Matrix
Gathers exact Owner SID, SDDL, Inheritance status, Explicit and Inherited ACEs,
and Effective Access permissions across all relevant repository and task directories.
"""
import os
import sys
import json
import subprocess
import tempfile
from pathlib import Path

def get_acl_details_powershell(path: Path):
    ps_script = f"""
    $p = '{str(path).replace("'", "''")}'
    $acl = Get-Acl -LiteralPath $p
    $owner = $acl.Owner
    $sddl = $acl.Sddl
    $areInherited = $acl.AreAccessRulesProtected
    $entries = @()
    foreach ($rule in $acl.Access) {{
        $entries += [PSCustomObject]@{{
            Identity = $rule.IdentityReference.Value
            AccessControlType = $rule.AccessControlType.ToString()
            FileSystemRights = $rule.FileSystemRights.ToString()
            IsInherited = $rule.IsInherited
            InheritanceFlags = $rule.InheritanceFlags.ToString()
            PropagationFlags = $rule.PropagationFlags.ToString()
        }}
    }}
    $out = [PSCustomObject]@{{
        Path = $p
        Owner = $owner
        SDDL = $sddl
        ProtectedFromInheritance = $areInherited
        Entries = $entries
    }}
    $out | ConvertTo-Json -Depth 4
    """
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True)
    if res.returncode == 0 and res.stdout.strip():
        try:
            return json.loads(res.stdout.strip())
        except Exception:
            return {"raw": res.stdout.strip()}
    return {"error": res.stderr.strip()}

def test_and_record_acl_matrix():
    print("=" * 70)
    print("EXTRACTING EXACT WINDOWS ACL EVIDENCE MATRIX")
    print("=" * 70)
    
    with tempfile.TemporaryDirectory() as base_tmp:
        base = Path(base_tmp)
        repo_root = base / "aeo_repo"
        repo_root.mkdir()
        
        # Structure
        git_dir = repo_root / ".git"
        git_dir.mkdir()
        git_objects = git_dir / "objects"
        git_objects.mkdir()
        git_refs = git_dir / "refs"
        git_refs.mkdir()
        git_info = git_dir / "info"
        git_info.mkdir()
        
        worktrees_dir = repo_root / ".aeo" / "worktrees"
        worktrees_dir.mkdir(parents=True)
        
        task_clone = worktrees_dir / "task-A"
        task_clone.mkdir()
        task_git = task_clone / ".git"
        task_git.mkdir()
        task_objects = task_git / "objects"
        task_objects.mkdir()
        
        # Apply the Stage 0.6.3 / 0.6.4 hardened DACL simulation:
        # Step C: Disable inheritance on .git, grant Full Control to current user, remove Authenticated Users
        import getpass
        current_user = getpass.getuser()
        
        # 1. Repo root: simulated worker deny write
        subprocess.run(["icacls", str(repo_root), "/deny", "*S-1-1-0:(OI)(CI)(W,D)"], capture_output=True)
        # 2. .git: inheritance disabled, orchestrator Full Control, discrete deny (WD,AD,DE,DC) for worker
        subprocess.run(["icacls", str(git_dir), "/inheritance:d"], capture_output=True)
        subprocess.run(["icacls", str(git_dir), "/grant", f"{current_user}:(OI)(CI)(F)"], capture_output=True)
        subprocess.run(["icacls", str(git_dir), "/remove", "NT AUTHORITY\\Authenticated Users"], capture_output=True)
        subprocess.run(["icacls", str(git_dir), "/deny", "*S-1-1-0:(OI)(CI)(WD,AD,DE,DC)"], capture_output=True)
        # 3. .git/info: Full Deny for worker
        subprocess.run(["icacls", str(git_info), "/deny", "*S-1-1-0:(OI)(CI)(F)"], capture_output=True)
        # 4. .aeo/worktrees: orchestrator Full Control, worker cannot create rogue folders in parent
        subprocess.run(["icacls", str(worktrees_dir), "/deny", "*S-1-1-0:(WD,AD)"], capture_output=True)
        # 5. task_clone: Worker Modify access
        subprocess.run(["icacls", str(task_clone), "/grant", f"{current_user}:(OI)(CI)(M)"], capture_output=True)
        
        targets = [
            ("Repository Root", repo_root),
            ("Canonical .git", git_dir),
            ("Canonical .git/objects", git_objects),
            ("Canonical .git/refs", git_refs),
            ("Canonical .git/info", git_info),
            (".aeo/worktrees", worktrees_dir),
            ("Task Clone (task-A)", task_clone),
            ("Task Clone .git", task_git),
            ("Task Clone objects", task_objects),
        ]
        
        acl_summary = []
        for name, p in targets:
            data = get_acl_details_powershell(p)
            acl_summary.append({
                "Directory": name,
                "Path": str(p),
                "Owner": data.get("Owner"),
                "SDDL": data.get("SDDL"),
                "InheritanceProtected": data.get("ProtectedFromInheritance"),
                "ExplicitACECount": len([e for e in data.get("Entries", []) if not e.get("IsInherited")]),
                "InheritedACECount": len([e for e in data.get("Entries", []) if e.get("IsInherited")]),
                "Entries": data.get("Entries", [])
            })
            print(f"\n--- {name} ---")
            print(f"  Owner: {data.get('Owner')}")
            print(f"  ProtectedFromInheritance: {data.get('ProtectedFromInheritance')}")
            print(f"  SDDL: {data.get('SDDL')[:50]}...")
            for entry in data.get("Entries", []):
                print(f"    [{entry.get('AccessControlType')}] {entry.get('Identity')}: {entry.get('FileSystemRights')} (Inherited={entry.get('IsInherited')})")
                
        # Save summary to scratch
        out_file = Path("scratch/acl_evidence_stage0_6_4.json")
        out_file.write_text(json.dumps(acl_summary, indent=2))
        print(f"\nACL Evidence saved to {out_file}")
        
        # Cleanup ACLs before tempdir removal
        subprocess.run(["icacls", str(git_info), "/remove:d", "*S-1-1-0"], capture_output=True)
        subprocess.run(["icacls", str(git_dir), "/remove:d", "*S-1-1-0"], capture_output=True)
        subprocess.run(["icacls", str(worktrees_dir), "/remove:d", "*S-1-1-0"], capture_output=True)
        subprocess.run(["icacls", str(repo_root), "/remove:d", "*S-1-1-0"], capture_output=True)

if __name__ == "__main__":
    test_and_record_acl_matrix()
