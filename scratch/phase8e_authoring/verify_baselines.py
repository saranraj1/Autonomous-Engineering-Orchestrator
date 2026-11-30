import os
import json
import hashlib

baselines = {
    'scratch/PHASE_8E_EXPERIMENT_DESIGN.md': 'a92ee70bfaeffc43bddf607f4cfe24a0fe66bcd2558364bbe1c60935a4b86b91',
    'scratch/phase8d_attempt8_raw.json': 'f0660e981253fa06cb93d772b85ed85816fc4ce9d2d0860aae64e2112632b665',
    'scratch/phase8d_attempt8_analysis.json': '6d1d576b531ba28c03b852968658fe520c237799164e789825c1bf5329a783d0'
}

for path, expected in baselines.items():
    with open(path, 'rb') as f:
        actual = hashlib.sha256(f.read()).hexdigest()
    assert actual == expected, f'Mismatch in {path}'
    print(f'VERIFIED: {path}')

cdir = 'scratch/phase8e_authoring/candidates'
cands = sorted(os.listdir(cdir))
print(f'Total candidates in {cdir}: {len(cands)}')
assert len(cands) == 36, f'Expected 36 candidates, found {len(cands)}'

# Load cumulative audit
audit = json.load(open('scratch/phase8e_authoring/reports/phase8e7_portfolio_audit.json', encoding='utf-8'))
print(f"Total authored: {audit['total_authored']}")
print(f"Total eligible: {audit['total_eligible']}")
print(f"Total rejected: {audit['total_rejected']}")
assert audit['total_authored'] == 36
assert audit['total_eligible'] == 30
assert audit['total_rejected'] == 6
print('ALL PRE-FLIGHT CHECKS PASSED!')
