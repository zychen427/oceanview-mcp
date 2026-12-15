from pathlib import Path
import os
import subprocess
import zipfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
_home = os.environ.get("OV_JDK") or os.environ.get("JAVA_HOME")
JDK = Path(_home).resolve() if _home else None
BUILD = ROOT / "build" / "v3"

if __name__ == "__main__":
    if not JDK or not (JDK/"bin/javac.exe").is_file():
        raise SystemExit("Set OV_JDK or JAVA_HOME to a full Windows JDK 21.")
    BUILD.mkdir(exist_ok=True, parents=True)
    for name, version in [('OvBridge', '8'), ('OvAttach', '17')]:
        subprocess.run([JDK/'bin/javac.exe', '--release', version, '-encoding', 'UTF-8',
                        '-d', BUILD, ROOT/'java'/f'{name}.java'], check=True)
    cls = 'local.oceanview.mcp.v3.OvBridge'
    path = cls.replace('.', '/') + '.class'
    dest = BUILD / 'ov-agent.jar'
    manifest = f'Manifest-Version: 1.0\r\nAgent-Class: {cls}\r\n\r\n'.encode()
    if dest.exists():
        with zipfile.ZipFile(dest) as old:
            if (old.namelist() == ['META-INF/MANIFEST.MF',path]
                    and old.read(path) == (BUILD/path).read_bytes()
                    and old.read('META-INF/MANIFEST.MF') == manifest):
                print("Agent already up to date")
                raise SystemExit(0)
    with TemporaryDirectory(dir=BUILD) as tmp:
        candidate = Path(tmp) / 'ov-agent.jar'
        with zipfile.ZipFile(candidate, 'w') as jar:
            jar.writestr('META-INF/MANIFEST.MF', manifest)
            jar.write(BUILD/path, path)
        candidate.replace(dest)
