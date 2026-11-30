import psutil

procs = []
for p in psutil.process_iter(['pid', 'name', 'memory_info']):
    try:
        mem = p.info['memory_info'].rss if p.info['memory_info'] else 0
        procs.append((p.info['pid'], p.info['name'], mem))
    except Exception:
        pass

procs.sort(key=lambda x: x[2], reverse=True)
for pid, name, mem in procs[:15]:
    print(f"{pid:6d} {name:25s} {mem / (1024*1024):8.1f} MB")
