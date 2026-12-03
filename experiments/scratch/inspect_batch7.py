import json

with open('scratch/phase8e_authoring/reports/batch7_qualification_report.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

for cid, cinfo in data['candidates'].items():
    print(f"Candidate: {cid} | Tier: {cinfo.get('tier')} | Eligible: {cinfo.get('eligible')} | Status: {cinfo.get('qualification_status')}")
    gates = cinfo.get("gates", {})
    for gname, gres in gates.items():
        status = gres.get("status") if isinstance(gres, dict) else gres
        if status != "PASS":
            print(f"   --> Gate {gname} FAILED: {status} | Error: {gres.get('error_message')}")
            if 'evidence' in gres:
                ev = gres['evidence']
                if 'oracle_verification' in ev:
                    print(f"       Oracle exit: {ev['oracle_verification'].get('exit_code')}")
                    print(f"       Oracle snippet: {ev['oracle_verification'].get('stdout_snippet')[:200]}")
