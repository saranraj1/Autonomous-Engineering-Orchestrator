import subprocess
import tempfile
import os
import time
import msvcrt

def main():
    td = tempfile.mkdtemp()
    try:
        lp = os.path.join(td, "test.lock")
        with open(lp, "wb") as f:
            f.write(b"x")

        code = (
            "import msvcrt, time, sys\n"
            f"f = open(r'{lp}', 'r+b')\n"
            "f.seek(0)\n"
            "msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)\n"
            "print('LOCKED', flush=True)\n"
            "time.sleep(30)\n"
        )
        p = subprocess.Popen(["python", "-c", code], stdout=subprocess.PIPE, text=True)
        out = p.stdout.readline()
        print("Subprocess output:", out.strip())

        f2 = open(lp, "r+b")
        f2.seek(0)
        try:
            msvcrt.locking(f2.fileno(), msvcrt.LK_NBLCK, 1)
            print("ERROR: Lock acquired while child alive!")
        except OSError:
            print("SUCCESS: Lock blocked while child alive")

        p.kill()
        p.wait()
        time.sleep(0.1)

        f2.seek(0)
        msvcrt.locking(f2.fileno(), msvcrt.LK_NBLCK, 1)
        print("SUCCESS: Lock acquired after child killed!")
        f2.seek(0)
        msvcrt.locking(f2.fileno(), msvcrt.LK_UNLCK, 1)
        f2.close()
    finally:
        import shutil
        shutil.rmtree(td, ignore_errors=True)

if __name__ == "__main__":
    main()
