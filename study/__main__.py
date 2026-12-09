"""Launch the review copy from the source ZIP or its extracted directory."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, is_zipfile


@contextmanager
def source_directory():
    entry = Path(sys.argv[0]).resolve()
    if entry.is_file() and is_zipfile(entry):
        with TemporaryDirectory(prefix="study-site-source-") as tmp:
            with ZipFile(entry) as source:
                source.extractall(tmp)
            yield Path(tmp)
    else:
        yield entry if entry.is_dir() else entry.parent


def main():
    parser = argparse.ArgumentParser(description="Try the participant study or the fictional walkthrough on this computer.")
    parser.add_argument("mode", nargs="?", default="baseline", choices=("baseline", "contrast", "video"),
                        help="baseline study (default), contrast-aware study, or video examples")
    parser.add_argument("--port", type=int, default=0, help="local port (default: an available port)")
    parser.add_argument("--profile", choices=("own_browser", "shared_windows"),
                        help="participant information for the selected study delivery setup")
    parser.add_argument("--as-administered", action="store_true", help="use the information letter and debrief displayed during the study")
    args = parser.parse_args()
    if args.mode == "video" and (args.profile or args.as_administered):
        parser.error("the information options apply to participant study previews")
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    with source_directory() as root:
        if args.mode == "video":
            script = root / "video" / "run_video.py"
            options = []
        else:
            script = root / "engine" / "run_study.py"
            condition = "baseline" if args.mode == "baseline" else "contrast_aware"
            options = ["--condition", condition]
            if args.as_administered:
                options.append("--as-administered")
            if args.profile:
                options.extend(["--profile", args.profile])
        return subprocess.call([sys.executable, "-B", str(script), *options, "--port", str(args.port)])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
