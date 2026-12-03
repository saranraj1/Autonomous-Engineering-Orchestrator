with open('scratch/phase8e_authoring/build_batch7_candidates.py', 'r', encoding='utf-8') as f:
    content = f.read()

old_c41 = '''    return CandidateTaskPackage(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        description="Implement a multi-node Raft consensus engine'''

new_c41 = '''    return CandidateTaskPackage(
        task_id=task_id,
        title="Raft Consensus State Machine with AppendEntries RPC & Leader Heartbeats",
        tier=tier,
        domain_family=domain_family,
        description="Implement a multi-node Raft consensus engine'''

old_c42 = '''    return CandidateTaskPackage(
        task_id=task_id,
        tier=tier,
        domain_family=domain_family,
        description="Implement a distributed read-repair cache mesh'''

new_c42 = '''    return CandidateTaskPackage(
        task_id=task_id,
        title="Distributed Read-Repair Cache Mesh with Version Vectors & Quorum Invalidation",
        tier=tier,
        domain_family=domain_family,
        description="Implement a distributed read-repair cache mesh'''

assert old_c41 in content, "old_c41 not found"
assert old_c42 in content, "old_c42 not found"

content = content.replace(old_c41, new_c41).replace(old_c42, new_c42)

with open('scratch/phase8e_authoring/build_batch7_candidates.py', 'w', encoding='utf-8') as f:
    f.write(content)

print("Successfully added titles to Candidate 41 and Candidate 42!")
