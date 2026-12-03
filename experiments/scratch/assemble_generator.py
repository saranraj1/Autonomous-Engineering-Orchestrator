with open('scratch/extracted_code_13719.py', 'r', encoding='utf-8') as f:
    text13719 = f.read()

start_idx = text13719.find('ELIGIBLE_STRUCTURAL_PROFILES = {')
end_idx = text13719.find('print(f"Loaded structural profiles')
profiles_and_rejections = text13719[start_idx:end_idx]

with open('scratch/phase8e_authoring/generate_phase8e8_audit_suite.py', 'r', encoding='utf-8') as f:
    target_text = f.read()

import re
# Find the import block
pattern = r'# Import existing structural profiles and rejections.*?\)'
target_text = re.sub(pattern, profiles_and_rejections, target_text, flags=re.DOTALL)

with open('scratch/phase8e_authoring/generate_phase8e8_audit_suite.py', 'w', encoding='utf-8') as f:
    f.write(target_text)

print('Successfully assembled scratch/phase8e_authoring/generate_phase8e8_audit_suite.py!')
