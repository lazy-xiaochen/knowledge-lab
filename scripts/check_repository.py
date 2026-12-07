"""Check Git candidates for ignored paths and produce a review snapshot."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(
    *args: str, data: bytes | None = None, statuses: tuple[int, ...] = (0,)
) -> bytes:
    result = subprocess.run(
        ["git", *args], check=False, cwd=ROOT, input=data, stdout=subprocess.PIPE
    )
    if result.returncode not in statuses:
        raise SystemExit(result.returncode)
    return result.stdout


def paths(raw: bytes) -> set[Path]:
    return {Path(os.fsdecode(path)) for path in raw.split(b"\0") if path}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot",
        type=Path,
        help="Copy candidates to a new directory under runtime/",
    )
    args = parser.parse_args()
    candidates = paths(
        git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    )
    tracked = git("ls-files", "--cached", "-z")
    ignored_tracked = paths(
        git(
            "check-ignore", "--no-index", "--stdin", "-z", data=tracked, statuses=(0, 1)
        )
    )
    if ignored_tracked:
        raise SystemExit(
            f"{len(ignored_tracked)} ignored paths are tracked. Check git ls-files locally."
        )
    for candidate in candidates:
        path = ROOT / candidate
        if (
            path.is_symlink()
            or not path.resolve().is_relative_to(ROOT)
            or not path.is_file()
        ):
            raise SystemExit(
                "Git candidates include a missing, linked or non-regular path."
            )
    if args.snapshot is not None:
        destination = (ROOT / args.snapshot).resolve()
        runtime = ROOT / "runtime"
        if destination == runtime or not destination.is_relative_to(runtime):
            raise SystemExit(
                "Review snapshots must use a new subdirectory of runtime/."
            )
        destination.mkdir(parents=True, exist_ok=False)
        for candidate in candidates:
            result = destination / candidate
            result.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / candidate, result)
    print(f"{len(candidates)} Git candidate files checked. No ignored tracked paths.")


if __name__ == "__main__":
    main()
