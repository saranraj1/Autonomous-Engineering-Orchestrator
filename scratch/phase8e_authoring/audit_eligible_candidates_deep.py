import os
import json

cdir = 'scratch/phase8e_authoring/candidates'
reports_dir = 'scratch/phase8e_authoring/reports'
audit = json.load(open(os.path.join(reports_dir, 'phase8e7_portfolio_audit.json'), encoding='utf-8'))

print("=== ELIGIBLE CANDIDATES BY TIER ===")
by_tier = {'Tier 1': [], 'Tier 2': [], 'Tier 3': []}
for c in audit['eligible_candidates']:
    cid = c['candidate_id']
    spec = json.load(open(os.path.join(cdir, cid, 'task_spec.json'), encoding='utf-8'))
    diff = json.load(open(os.path.join(cdir, cid, 'difficulty_record.json'), encoding='utf-8'))
    by_tier[c['tier']].append({
        'id': cid,
        'title': spec['title'],
        'domain': diff.get('domain_family'),
        'files': len(spec.get('expected_files', [])),
        'modules': diff.get('relevant_modules_count'),
        'topology': diff.get('dependency_graph_characteristics'),
    })

for t, cands in by_tier.items():
    print(f"\n{t} ({len(cands)} tasks):")
    for c in cands:
        print(f"  [{c['id']}] {c['title']} | Files: {c['files']} | Modules: {c['modules']}")

print("\n=== REJECTED CANDIDATES ===")
for c in audit['rejected_candidates']:
    print(f"  [{c['candidate_id']}] ({c['tier']}) {c['title']} -> {c['rejection_reason'][:70]}")
