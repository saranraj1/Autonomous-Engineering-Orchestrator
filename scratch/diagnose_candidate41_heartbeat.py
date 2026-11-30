import tempfile
import shutil
import subprocess
import sys

with tempfile.TemporaryDirectory() as td:
    shutil.copytree('scratch/phase8e_authoring/candidates/p8e-calibration-41/workspace', td, dirs_exist_ok=True)
    shutil.copytree('scratch/phase8e_authoring/candidates/p8e-calibration-41/oracle/src', td + '/src', dirs_exist_ok=True)
    code = """
from src.raft_consensus.raft_node import RaftNode
from src.raft_consensus.rpc_transport import InMemoryRpcTransport

transport = InMemoryRpcTransport()
peers = ["node2", "node3"]
n1 = RaftNode("node1", peers, transport)
n2 = RaftNode("node2", ["node1", "node3"], transport)
n3 = RaftNode("node3", ["node1", "node2"], transport)

assert n1.start_election(now=1.0) is True

cmd = {"op": "SET", "key": "cluster_name", "value": "omega_alpha"}
success = n1.replicate_entry(cmd)
assert success is True

print("Before heartbeat:")
print("  n1 state machine:", n1.state_machine.get("cluster_name"))
print("  n2 state machine:", n2.state_machine.get("cluster_name"))
print("  n3 state machine:", n3.state_machine.get("cluster_name"))

# Now simulate subsequent heartbeat from leader
for peer in n1.peers:
    transport.send_append_entries(
        peer,
        term=n1.current_term,
        leader_id=n1.node_id,
        prev_log_index=n1.log_mgr.last_log_index(),
        prev_log_term=n1.log_mgr.last_log_term(),
        entries=[],
        leader_commit=n1.log_mgr.commit_index,
    )

print("After heartbeat:")
print("  n1 state machine:", n1.state_machine.get("cluster_name"))
print("  n2 state machine:", n2.state_machine.get("cluster_name"))
print("  n3 state machine:", n3.state_machine.get("cluster_name"))
"""
    res = subprocess.run([sys.executable, '-c', code], cwd=td, capture_output=True, text=True)
    print("STDOUT:\n", res.stdout)
    print("STDERR:\n", res.stderr)
