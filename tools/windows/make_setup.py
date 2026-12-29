"""Package an existing AxolBeam portable payload without modifying it."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
FRAMEWORK = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(archive, output, isolated, preview):
    output.mkdir(parents=True, exist_ok=True)
    target = output / "AxolBeam Setup x64.exe"
    if target.exists() or (output / "SHA256.txt").exists():
        raise FileExistsError("Choose a new output directory")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        payload = work / "application.zip"
        launcher = work / "AxolBeam.exe"
        with zipfile.ZipFile(archive) as source:
            for file in ("axolbeam.ico", "axolbeam-maskottchen.png"):
                (work / file).write_bytes(source.read("AxolBeam/axolbeam/branding/" + file))
            flags = [str(FRAMEWORK / "csc.exe"), "/nologo", "/platform:x64",
                     "/optimize+", "/codepage:65001", "/win32icon:axolbeam.ico"]
            subprocess.run(flags + ["/target:winexe", "/out:AxolBeam.exe"] +
                           (["/define:ISOLATED_PROFILE"] if isolated else []) +
                           [HERE / "Start.cs"], cwd=work, check=True)
            entries = []
            seen = set()
            with zipfile.ZipFile(payload, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as dest:
                for name in source.namelist():
                    rel = name.removeprefix("AxolBeam/")
                    if (rel == name or not rel or name.lower() in seen or
                            set(rel.split("/")) & {"", ".", ".."} or
                            any(c in rel for c in "\\:\r\n")):
                        raise ValueError(name)
                    seen.add(name.lower())
                    if rel == "AxolBeam.exe":
                        data = launcher.read_bytes()
                    elif rel == "START-HERE.txt":
                        data = b"AxolBeam\r\nOpen AxolBeam.exe to get started.\r\n"
                    else:
                        data = source.read(name)
                    entries.append(f"{digest(data).upper()} {rel}\n")
                    dest.writestr(name, data)
        (work / "files").write_text("".join(entries), encoding="utf-8")
        (work / "digest").write_text(digest(payload.read_bytes()).upper(), encoding="ascii")
        resources = {"files": work / "files", "texts": HERE / "texts.xml"}
        for mode, file in (("REMOVE", "Uninstall.exe"), ("CHECK", "Check.exe"), ("SETUP", target.name)):
            args = flags + ["/target:" + ("exe" if mode == "CHECK" else "winexe"),
                            "/define:" + mode, "/out:" + file,
                            "/win32manifest:" + str(HERE / "Setup.manifest"),
                            "/r:System.IO.Compression.dll", "/r:System.Xaml.dll"]
            args += ["/r:" + str(FRAMEWORK / "WPF" / (lib + ".dll"))
                     for lib in ("PresentationFramework", "PresentationCore", "WindowsBase")]
            if mode != "REMOVE":
                resources.update(zip=payload, digest=work / "digest", remove=work / "Uninstall.exe",
                                 ui=HERE / "Setup.xaml", logo=work / "axolbeam-maskottchen.png")
            args += [f"/resource:{path},{key}" for key, path in resources.items()]
            subprocess.run(args + [HERE / "Setup.cs"], cwd=work, check=True)
            if mode == "CHECK":
                subprocess.run([work / file], cwd=work, check=True, timeout=120)
                if preview:
                    preview.mkdir(exist_ok=True, parents=True)
                    for image in work.glob("Setup-*.png"):
                        shutil.copyfile(image, preview / image.name)
        shutil.copyfile(work / target.name, target)
        (output / "SHA256.txt").write_text(
            f"{digest(target.read_bytes())}  {target.name}\n", encoding="ascii")
        print(target, len(entries))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--isolated-profile", action="store_true")
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    build(args.archive, args.output, args.isolated_profile, args.preview)
