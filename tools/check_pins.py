#!/usr/bin/env python3
"""Fail when Kiroku's pinned values drift apart.

toolchain.toml and hangar.toml are the authorities; src/kicore.fk mirrors
them as FREAK constants because a FREAK program can't read its manifest at
run time. Usage: python3 tools/check_pins.py
"""
import pathlib
import re
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def constant(source: str, name: str) -> str:
    match = re.search(r'^fixed pilot ' + name + r' = "([^"]*)"', source, re.M)
    if not match:
        sys.exit(f"check_pins: {name} not found in src/kicore.fk")
    return match.group(1)


def main() -> int:
    toolchain = tomllib.loads((ROOT / "toolchain.toml").read_text())
    project = tomllib.loads((ROOT / "hangar.toml").read_text())["project"]
    core = (ROOT / "src" / "kicore.fk").read_text()
    pairs = [
        ("KI_VERSION", project["version"], "hangar.toml [project] version"),
        ("KI_FREAK_PIN", toolchain["freak"]["version"], "toolchain.toml [freak] version"),
        ("KI_GIT_MINIMUM", toolchain["git"]["minimum"], "toolchain.toml [git] minimum"),
    ]
    failed = False
    for name, expected, where in pairs:
        actual = constant(core, name)
        if actual != expected:
            print(f"check_pins: {name} is {actual!r} but {where} is {expected!r}")
            failed = True
    release = toolchain["freak"]["release"]
    if not release.endswith("/v" + toolchain["freak"]["version"]):
        print(f"check_pins: release URL {release!r} does not name v{toolchain['freak']['version']}")
        failed = True
    for key in ("linux_x64_sha256", "linux_arm64_sha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", toolchain["freak"][key]):
            print(f"check_pins: {key} is not a SHA-256 hex digest")
            failed = True
    if failed:
        return 1
    print("check_pins: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
