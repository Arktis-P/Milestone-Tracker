"""Version management helper for OOTP 27 Milestone Tracker.

Version format: MAJOR.MINOR.PATCH.BUILD (4-part numeric version, e.g. 0.1.0.1)
  - MAJOR : Breaking / major milestone release  (--major -> X+1.0.0.1)
  - MINOR : New feature release                 (--minor -> X.Y+1.0.1)
  - PATCH : Bugfix / small improvement release  (--patch -> X.Y.Z+1.1)
  - BUILD : Auto-incremented on every build     (--build / default -> X.Y.Z.B+1)

The version is stored in the root VERSION file and synchronized into the native
launcher metadata (launcher_native.cs and launcher_native.rc) while keeping the
external executable filename fixed as "Milestone Tracker.exe".
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT_DIR / "VERSION"
LAUNCHER_CS = ROOT_DIR / "tools" / "native_launcher" / "launcher_native.cs"
LAUNCHER_RC = ROOT_DIR / "tools" / "native_launcher" / "launcher_native.rc"


def parse_version(raw: str) -> Tuple[int, int, int, int]:
    cleaned = (raw or "").strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:]
    core = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts = [p for p in core.split(".") if p != ""]
    if not parts or any(not p.isdigit() for p in parts) or len(parts) > 4:
        raise ValueError(f"Invalid version format: {raw!r} (expected MAJOR.MINOR.PATCH[.BUILD])")
    nums = [int(p) for p in parts]
    while len(nums) < 4:
        nums.append(0)
    return (nums[0], nums[1], nums[2], nums[3])


def format_version(parts: Tuple[int, int, int, int]) -> str:
    return f"{parts[0]}.{parts[1]}.{parts[2]}.{parts[3]}"


def bump_tuple(parts: Tuple[int, int, int, int], part: str) -> Tuple[int, int, int, int]:
    major, minor, patch, build = parts
    if part == "major":
        return (major + 1, 0, 0, 1)
    if part == "minor":
        return (major, minor + 1, 0, 1)
    if part == "patch":
        return (major, minor, patch + 1, 1)
    if part == "build":
        return (major, minor, patch, build + 1)
    raise ValueError(f"Unknown bump part: {part!r}")


def sync_launcher_metadata(version_tuple: Tuple[int, int, int, int], root: Path = ROOT_DIR) -> None:
    ver_dot = format_version(version_tuple)
    ver_comma = ",".join(str(x) for x in version_tuple)

    cs_path = root / "tools" / "native_launcher" / "launcher_native.cs"
    if cs_path.exists():
        text = cs_path.read_text(encoding="utf-8")
        new_text = re.sub(
            r'\[assembly:\s*AssemblyVersion\("[^"]*"\)\]',
            f'[assembly: AssemblyVersion("{ver_dot}")]',
            text,
        )
        new_text = re.sub(
            r'\[assembly:\s*AssemblyFileVersion\("[^"]*"\)\]',
            f'[assembly: AssemblyFileVersion("{ver_dot}")]',
            new_text,
        )
        if new_text != text:
            cs_path.write_text(new_text, encoding="utf-8")

    rc_path = root / "tools" / "native_launcher" / "launcher_native.rc"
    if rc_path.exists():
        text = rc_path.read_text(encoding="utf-8")
        new_text = re.sub(r"(?m)^FILEVERSION\s+[0-9,]+", f"FILEVERSION {ver_comma}", text)
        new_text = re.sub(r"(?m)^PRODUCTVERSION\s+[0-9,]+", f"PRODUCTVERSION {ver_comma}", new_text)
        new_text = re.sub(
            r'VALUE\s+"FileVersion",\s*"[^"]*"',
            f'VALUE "FileVersion", "{ver_dot}"',
            new_text,
        )
        new_text = re.sub(
            r'VALUE\s+"ProductVersion",\s*"[^"]*"',
            f'VALUE "ProductVersion", "{ver_dot}"',
            new_text,
        )
        if new_text != text:
            rc_path.write_text(new_text, encoding="utf-8")

    installer_dir = root / "tools" / "installer"
    if installer_dir.exists():
        # PyInstaller Windows version resource file
        pyi_ver = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({ver_comma}),
    prodvers=({ver_comma}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', 'Arktis-P'),
            StringStruct('FileDescription', 'OOTP 27 Milestone Tracker'),
            StringStruct('FileVersion', '{ver_dot}'),
            StringStruct('InternalName', 'Milestone Tracker'),
            StringStruct('OriginalFilename', 'Milestone Tracker.exe'),
            StringStruct('ProductName', 'OOTP 27 Milestone Tracker'),
            StringStruct('ProductVersion', '{ver_dot}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
        (installer_dir / "version_info.txt").write_text(pyi_ver, encoding="utf-8")
        (installer_dir / "version.iss").write_text(
            f'#define MyAppVersion "{ver_dot}"\n',
            encoding="utf-8",
        )


def bump_version_file(part: str = "build", root: Path = ROOT_DIR, sync: bool = True) -> Tuple[str, str]:
    vf = root / "VERSION"
    raw = vf.read_text(encoding="utf-8").strip() if vf.exists() else "0.1.0.0"
    old_tuple = parse_version(raw)
    new_tuple = old_tuple if part == "none" else bump_tuple(old_tuple, part)
    old_str = format_version(old_tuple)
    new_str = format_version(new_tuple)
    if new_str != raw or not vf.exists():
        vf.write_text(new_str + "\n", encoding="utf-8")
    if sync:
        sync_launcher_metadata(new_tuple, root=root)
    return old_str, new_str


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bump and sync Milestone Tracker app version.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--build", action="store_true", help="Increment BUILD number (default).")
    group.add_argument("--patch", action="store_true", help="Increment PATCH and reset BUILD to 1.")
    group.add_argument("--minor", action="store_true", help="Increment MINOR, reset PATCH=0, BUILD=1.")
    group.add_argument("--major", action="store_true", help="Increment MAJOR, reset MINOR=0, PATCH=0, BUILD=1.")
    group.add_argument("--sync-only", action="store_true", help="Do not increment; only sync metadata.")
    group.add_argument("--print", dest="print_only", action="store_true", help="Print current VERSION and exit.")
    args = parser.parse_args(argv)

    if args.print_only:
        raw = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.exists() else "0.1.0.0"
        print(format_version(parse_version(raw)))
        return 0

    if args.major:
        part = "major"
    elif args.minor:
        part = "minor"
    elif args.patch:
        part = "patch"
    elif args.sync_only:
        part = "none"
    else:
        part = "build"

    old_str, new_str = bump_version_file(part=part, root=ROOT_DIR, sync=True)
    if part == "none":
        print(f"Version synced: v{new_str}")
    else:
        print(f"Version bumped ({part}): v{old_str} -> v{new_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
