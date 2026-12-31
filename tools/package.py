"""Build the portable Windows x64 release offline after npm run build."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PYTHON = Path(sys.base_prefix)
MODULES = ("app.py", "analysis.py", "catalogs.py", "conversion.py", "discovery.py", "enrichment.py", "google_api.py", "keywords.py",
           "library.py", "matcher.py", "media.py", "music_metadata.py", "openverse.py", "organizer.py",
           "public_playlist.py", "releases.py", "studio.py", "youtube_search.py")

# FFmpeg n9.1-69-g8cae55430e for Windows x64. Only ship verified files
# from the tracked portable tree, never an arbitrary local converter.
FFMPEG_FILES = {
    "Needle/ffmpeg.exe": "8822ca3095696cbb023188b4477ec4ebd89333b97cf835935d5294265284fbe2",
    "Needle/avcodec-63.dll": "64d9492f128d6cf61758138ea8f784345817a58be6b5d4be0d92b095e282586d",
    "Needle/avdevice-63.dll": "d270335ccf74f09e3ef4770b82bc567ad4182ca598988bae4a43fc464f1833e0",
    "Needle/avfilter-12.dll": "fbb9fc68ccb11eeb90cdeb88eac908719495ea6196b219801f659b59be1a8295",
    "Needle/avformat-63.dll": "354c211b34f81607066b777101dcdf48e3ff2d99b748b28d29dc7a0603c9929b",
    "Needle/avutil-61.dll": "436d4790a2e4576d0ddce6f23377eba2a0afe81c4aa142038dfecfd608021393",
    "Needle/swresample-7.dll": "d3c96491c5e52cfff8d05ac112d4797a1c8bdd1e31f2ce45bb3d698ad1414903",
    "Needle/swscale-10.dll": "b057f0bfd59ec5f9932f7b31eb9e29666122cc11caca544841c14808c5cd9acc",
    "Needle/internal/licenses/FFmpeg-LGPLv3.txt": "da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768",
    "Needle/internal/licenses/FFmpeg-GPLv3.txt": "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903",
    "Needle/internal/licenses/FFmpeg-build.txt": "3e88621bd7d61498c8a2006456aa064880df634d8a1d0274343e8d95439c445b",
}

LAUNCHER = r'''
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Needle")]
[assembly: System.Reflection.AssemblyDescription("Needle music library checker")]

internal static class Needle {
    [STAThread]
    private static int Main(string[] args) {
        try {
            string home = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "internal");
            string runtime = Path.Combine(home, "runtime");
            string options = "-I -S -B -X utf8 app.py";
            if (args.Length != 0) {
                if (args.Length != 2 || args[0] != "--test-port-file") return 2;
                string path = Path.GetFullPath(args[1]);
                if (path.Contains("\"") || path.EndsWith("\\")) return 2;
                options += " --test-port-file \"" + path + "\"";
            }
            var start = new ProcessStartInfo(Path.Combine(runtime, "pythonw.exe"), options);
            start.WorkingDirectory = home;
            start.CreateNoWindow = true;
            start.UseShellExecute = false;
            start.EnvironmentVariables.Remove("TCLLIBPATH");
            start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(runtime, "tcl", "tcl8.6");
            start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(runtime, "tcl", "tk8.6");
            using (var process = Process.Start(start)) {
                process.WaitForExit();
                if (process.ExitCode != 0 && args.Length == 0)
                    MessageBox.Show("Needle stopped unexpectedly. Check that the entire ZIP was extracted.", "Needle");
                return process.ExitCode;
            }
        } catch (Exception ex) {
            if (args.Length == 0) MessageBox.Show(ex.Message, "Needle");
            return 1;
        }
    }
}
'''

MANIFEST = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity name="Needle" version="1.8.2.0" type="win32" processorArchitecture="amd64"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security><requestedPrivileges>
      <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
    </requestedPrivileges></security>
  </trustInfo>
</assembly>'''


def compile_launcher(build: Path):
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    (build / "Needle.cs").write_text(LAUNCHER, encoding="utf-8")
    (build / "Needle.manifest").write_text(MANIFEST, encoding="utf-8")
    icon = ROOT / "public/needle.ico"
    args = [compiler, "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
            "/reference:System.Windows.Forms.dll", "/win32manifest:Needle.manifest",
            "/out:Needle.exe"]
    if icon.is_file():
        args.append(f"/win32icon:{icon}")
    # Keep the compiler's intermediate files in this project's build directory.
    env = dict(os.environ, TEMP=str(build), TMP=str(build))
    subprocess.run([*args, "Needle.cs"], cwd=build, env=env, check=True)


def add(archive: ZipFile, name: str, data: bytes):
    # ZIP members get a fixed timestamp, independent of local file modification times.
    archive.writestr(ZipInfo(name), data, compress_type=archive.compression)


def add_ffmpeg(archive: ZipFile, dist: Path):
    for name, expected in FFMPEG_FILES.items():
        source = dist / name
        if source.resolve() != source or not source.is_file():
            raise SystemExit(f"Missing or redirected {name}. Restore the tracked FFmpeg files.")
        data = source.read_bytes()
        if sha256(data).hexdigest() != expected:
            raise SystemExit(f"Unexpected {name} checksum. Restore the pinned FFmpeg distribution.")
        add(archive, name, data)


def build_stdlib(build: Path):
    lib = PYTHON / "Lib"
    with ZipFile(build / "python312.zip", "w") as stdlib:
        for entry in sorted(lib.iterdir()):
            if entry.stem not in sys.stdlib_module_names or entry.name in {
                "ensurepip", "idlelib", "turtledemo", "venv", "unittest", "ssl.py",
            }:
                continue
            sources = sorted(entry.rglob("*.py")) if entry.is_dir() else [entry]
            for source in sources:
                if source.suffix == ".py" and "test" not in source.relative_to(lib).parts:
                    add(stdlib, source.relative_to(lib).as_posix(), source.read_bytes())


def runtime(archive: ZipFile, build: Path):
    base = "Needle/internal/runtime/"
    for name in ("pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        add(archive, base + name, (PYTHON / name).read_bytes())
    add(archive, base + "python312.zip", (build / "python312.zip").read_bytes())
    # Some Python distributions load local certificate policy beside ssl.py.
    # Preserve that relative path and the runtime's existing verification behavior.
    add(archive, base + "Lib/ssl.py", (PYTHON / "Lib/ssl.py").read_bytes())
    policy = PYTHON / "Lib/codex-rejected-cas.pem"
    if policy.exists():
        add(archive, base + "Lib/" + policy.name, policy.read_bytes())
    # Isolate the interpreter from the registry, PYTHONPATH, site-packages and CWD.
    add(archive, base + "python312._pth", b"python312.zip\nLib\nDLLs\n.\n..\n")
    for dll in sorted((PYTHON / "DLLs").iterdir()):
        if dll.suffix in {".dll", ".pyd"} and "test" not in dll.stem:
            add(archive, base + "DLLs/" + dll.name, dll.read_bytes())
    for folder in ("tcl8", "tcl8.6", "tk8.6"):
        for path in sorted((PYTHON / "tcl" / folder).rglob("*")):
            if path.is_file() and "demos" not in path.parts:
                add(archive, base + path.relative_to(PYTHON).as_posix(), path.read_bytes())

    notices = "Needle/internal/licenses/"
    for package in ("react", "react-dom", "scheduler", "lucide-react"):
        text = (ROOT / "node_modules" / package / "LICENSE").read_bytes()
        add(archive, notices + package + ".txt", text)
    apache = ROOT / "node_modules/detect-libc/LICENSE"
    if not apache.exists():
        apache = ROOT / "node_modules/playwright/LICENSE"
    add(archive, notices + "Apache-2.0.txt", apache.read_bytes())
    add(archive, notices + "Runtime.txt", f"""Needle for Windows x64
CPython {sys.version.split()[0]} with a subset of the original standard library.
See ../runtime/LICENSE.txt for Python, Microsoft runtime, Tcl/Tk and related notices.
The accompanying OpenSSL 3 libraries are distributed under Apache License 2.0.
See Apache-2.0.txt and https://www.openssl.org/
SQLite is in the public domain. See https://www.sqlite.org/copyright.html
""".encode())


def main():
    if sys.version_info[:2] != (3, 12) or sysconfig.get_platform() != "win-amd64":
        raise SystemExit("Run this build with Windows x64 CPython 3.12.")
    if not (ROOT / "web/index.html").is_file():
        raise SystemExit("Run npm.cmd run build first.")
    build, dist = ROOT / "build/portable", ROOT / "dist"
    for directory in (build, dist):
        if directory.resolve() != directory:
            raise SystemExit(f"Expected a local project directory at {directory}")
        directory.mkdir(parents=True, exist_ok=True)
    compile_launcher(build)
    build_stdlib(build)
    # Only include explicit inputs. Local settings and unrelated files stay out.
    pending = build / "Needle-Windows.zip"
    with ZipFile(pending, "w", compression=ZIP_DEFLATED) as archive:
        add_ffmpeg(archive, dist)
        add(archive, "Needle/Needle.exe", (build / "Needle.exe").read_bytes())
        guide = (ROOT / "README.md").read_text(encoding="utf-8").split("## Build and verify")[0]
        add(archive, "Needle/Getting started.txt", guide.replace("**","").replace(chr(96),"").encode("utf-8-sig"))
        runtime(archive, build)
        for name in MODULES:
            add(archive, "Needle/internal/" + name, (ROOT / name).read_bytes())
        for asset in sorted((ROOT / "web").rglob("*")):
            if not asset.is_file():
                continue
            if asset.resolve() != asset or asset.suffix.lower() not in {
                ".html", ".css", ".js", ".ico", ".svg", ".png", ".webp", ".woff", ".woff2",
            }:
                raise SystemExit(f"Unexpected file in web build: {asset.name}")
            add(archive, "Needle/internal/" + asset.relative_to(ROOT).as_posix(), asset.read_bytes())
    with ZipFile(pending) as bundle:
        for member in bundle.namelist():
            if member in FFMPEG_FILES:
                continue  # Already verified in place. Do not rewrite the build inputs.
            target = dist / member
            if target.resolve() != target:
                raise SystemExit(f"Unexpected redirected output path: {target}")
            bundle.extract(member, dist)
    output = pending.replace(dist / pending.name)
    print(f"Created {dist / 'Needle/Needle.exe'}")
    print(f"Created {output} ({output.stat().st_size / 1048576:.1f} MiB)")


if __name__ == "__main__":
    main()
