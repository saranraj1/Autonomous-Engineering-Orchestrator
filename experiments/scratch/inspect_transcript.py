import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

path = r'C:\Users\tamil\.gemini\antigravity-ide\brain\362004f2-9db3-4faf-a8e4-d25df05320e3\.system_generated\logs\transcript.jsonl'
with open(path, 'r', encoding='utf-8') as f:
    for idx, line in enumerate(f):
        if idx == 174:
            obj = json.loads(line)
            print(f"=== FULL CONTENT OF STEP 174 (USER_INPUT for Phase 8E.9) ===")
            print(obj.get('content', ''))
