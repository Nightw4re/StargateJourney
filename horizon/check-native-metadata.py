"""Convert into a private package and type-check it against the installed Horizon SDK."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
STAGING = HERE / "run-dev.ps1"


def check_menu_schemas(package):
    for definition in sorted((package / "data").glob("*/horizon/menu/**/*.json")):
        menu = json.loads(definition.read_text(encoding="utf-8-sig"))
        relative = definition.relative_to(package).as_posix()
        if not isinstance(menu, dict):
            raise ValueError(f"{relative}: expected a menu object")
        names = (("slots", 1, None), ("data_slots", 0, 0))
        for name, minimum, default in names:
            value = menu.get(name, default)
            if type(value) is not int or not minimum <= value <= 256:
                raise ValueError(
                    f"{relative}: {name} must be an integer from {minimum} to 256"
                )


def verify_install(package, snapshot):
    if snapshot.get("schema") != 1 or not snapshot.get("staged_pack_files"):
        raise ValueError("Expected a complete conversion coverage snapshot")
    staged_build = snapshot.get("staged_build_files")
    if staged_build is None:
        # Older snapshots tracked only selected build inputs.
        staged_build = dict(snapshot["generated_stage_rust"])
        for module in (snapshot.get("java2rust_modules") or {}).values():
            staged_build["src/" + module["module"]] = module["sha256"]
        native_root = "horizon/native-dev/"
        for original, digest in snapshot.get("native_adapter_sources", {}).items():
            if original.startswith(native_root):
                staged_build[original[len(native_root):]] = digest
    else:
        if not {"Cargo.toml", "horizon-mod.toml", "src/lib.rs"} <= staged_build.keys():
            raise ValueError("Expected native manifests and the staged mod entry point")
        expected_files = snapshot["staged_pack_files"].keys() | staged_build.keys()
        for directory in ("assets", "data", "src"):
            for path in (package / directory).rglob("*"):
                if path.is_file() and path.relative_to(package).as_posix() not in expected_files:
                    raise ValueError(f"Installed package contains unexpected {path.relative_to(package).as_posix()}")
    expected = {**snapshot["staged_pack_files"], **staged_build}

    summary = hashlib.sha256()
    for name, digest in sorted(expected.items()):
        relative = PurePosixPath(name)
        if relative.is_absolute() or "\\" in name or ":" in name or ".." in relative.parts:
            raise ValueError(f"Invalid packaged path in conversion report: {name}")
        path = package / relative
        if not path.is_file():
            raise ValueError(f"Installed package is missing {name}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError(f"Installed package differs at {name}")
        summary.update(f"{name}\0{actual}\n".encode("utf-8"))
    return len(expected), summary.hexdigest()


def verify_prepared(package, snapshot):
    modules = snapshot.get("java2rust_modules")
    build_files = snapshot.get("staged_build_files")
    if not modules or not build_files:
        raise ValueError("Expected a -ConvertOnly package with translated Java modules")
    for module in modules.values():
        if build_files.get("src/" + module["module"]) != module["sha256"]:
            raise ValueError(f"Prepared package has no matching build entry for {module['module']}")
    return verify_install(package, snapshot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-stage", action="store_true",
                        help="Refresh target/horizon-dev using the normal converter and keep its package and reports.")
    parser.add_argument("--package", type=Path,
                        help="Check an already converted mod directory instead of regenerating it.")
    parser.add_argument("--unit-tests", action="store_true",
                        help="Compile and run only the native mod's Rust unit tests against the prebuilt SDK.")
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument("--verify-install", type=Path,
                              help="Check an installed package against a conversion coverage snapshot without compiling.")
    verification.add_argument("--verify-prepared", type=Path,
                              help="Verify the prepared package and its generated Java modules before building.")
    options = parser.parse_args()
    snapshot_path = options.verify_install or options.verify_prepared
    if snapshot_path:
        if not options.package or options.keep_stage or options.unit_tests:
            parser.error("Package verification requires --package without a build or test action.")
        label = "Prepared" if options.verify_prepared else "Installed"
        try:
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8-sig"))
            verify = verify_prepared if options.verify_prepared else verify_install
            count, digest = verify(options.package, snapshot)
        except (OSError, KeyError, ValueError) as error:
            raise SystemExit(f"{label} package verification failed: {error}") from error
        print(f"{label} package matches {count} conversion entries. Content SHA-256: {digest}")
        return
    if options.keep_stage and options.package:
        parser.error("--package reads an existing package and cannot be combined with --keep-stage.")
    launcher = Path(os.environ.get("HORIZON_LAUNCHER_HOME") or (Path(os.environ["APPDATA"]) / "horizon-launcher"))
    version = re.search(r"^\$horizonVersion = 'nightly-[^']+-([a-f0-9]+)'$", STAGING.read_text(encoding="utf-8"), re.M)
    if not version:
        raise SystemExit("The Horizon version pin in run-dev.ps1 could not be read.")
    sdks = list((launcher / "native/prebuilt").glob(version[1] + "*-x86_64-pc-windows-gnu"))
    compiler = launcher / "rust/1.99.1-x86_64-pc-windows-gnu/bin/rustc.exe"
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if len(sdks) != 1 or not compiler.is_file() or not shell:
        raise SystemExit("The pinned prebuilt Horizon SDK, its launcher toolchain and PowerShell are required.")
    sdk = sdks[0]
    with tempfile.TemporaryDirectory(prefix="sgjourney-metadata-") as folder:
        scratch = Path(folder)
        env = {**os.environ, "CARGO_BUILD_JOBS": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        package_root = HERE / "target/horizon-dev" if options.keep_stage else scratch
        stage_args = [] if options.keep_stage else ["-ScratchRoot", str(scratch)]
        if not options.package:
            subprocess.run([shell, "-NoProfile", "-File", str(STAGING), "-ConvertOnly", *stage_args],
                           check=True, env=env, cwd=HERE.parent)
        package = options.package.resolve() if options.package else package_root / "stargatejourney"
        try:
            check_menu_schemas(package)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        args = [str(compiler), "--edition=2024", "-Awarnings",
                "--crate-name", "mod_stargatejourney_dev", "-C", "prefer-dynamic"]
        for path in (sdk / "api/deps", sdk / "api/host", sdk / "runtime/deps"):
            args += ["-L", "dependency=" + str(path)]
        for library in ("mod_api", "mod_vocab"):
            args += ["--extern", f"{library}={sdk / 'runtime/deps' / (library + '.dll')}"]
        source = package / "src/lib.rs"
        if options.unit_tests:
            exe = scratch / "native-mod-tests.exe"
            subprocess.run([*args, "--test", "-o", str(exe), str(source)], check=True, cwd=scratch)
            runtime = [compiler.parent, sdk / "runtime/deps", sdk / "api/host", sdk / "api/deps"]
            env["PATH"] = os.pathsep.join([*map(str, runtime), env.get("PATH", "")])
            subprocess.run([str(exe), "--test-threads=1"], check=True, cwd=scratch, env=env)
        else:
            subprocess.run([*args, "--crate-type=dylib", "--emit=metadata", "--out-dir", str(scratch),
                            str(source)], check=True, cwd=scratch)
            print("Native mod passed the Horizon SDK type check.")


if __name__ == "__main__":
    main()

