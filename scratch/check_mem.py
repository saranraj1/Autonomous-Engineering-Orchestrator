import psutil

mem = psutil.virtual_memory()
swap = psutil.swap_memory()
print(f"RAM Total: {mem.total / (1024**3):.2f} GB | Available: {mem.available / (1024**3):.2f} GB | Used%: {mem.percent}%")
print(f"Swap Total: {swap.total / (1024**3):.2f} GB | Free: {swap.free / (1024**3):.2f} GB | Used%: {swap.percent}%")

python_procs = [p for p in psutil.process_iter(['pid', 'name', 'memory_info']) if 'python' in p.info['name'].lower() or 'ollama' in p.info['name'].lower()]
print(f"Count of python/ollama processes: {len(python_procs)}")
for p in python_procs:
    mem_mb = p.info['memory_info'].rss / (1024*1024) if p.info['memory_info'] else 0
    print(f"  PID {p.info['pid']}: {p.info['name']} ({mem_mb:.1f} MB)")
