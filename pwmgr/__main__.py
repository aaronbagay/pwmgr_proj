"""Entry point: ``python -m pwmgr [vault-path]`` or ``pwmgr [vault-path]``."""

import argparse
from pathlib import Path

DEFAULT_PATH = Path.home() / ".pwmgr" / "vault.pwm"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="pwmgr", description="Local encrypted password manager")
    parser.add_argument("path", nargs="?", default=str(DEFAULT_PATH),
                        help=f"vault file (default: {DEFAULT_PATH})")
    path = Path(parser.parse_args(argv).path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    from .tui import PwmgrApp  # imported late so --help stays fast

    PwmgrApp(path).run()


if __name__ == "__main__":
    main()
