import argparse

import memdeck


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memdeck", description="Universal agent memory manager")
    parser.add_argument("--version", action="version", version=f"memdeck {memdeck.__version__}")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    parser.add_argument(
        "--config", default=None, help="Path to config file (default ~/.memdeck/config.json)"
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser")
    parser.add_argument("--setup", action="store_true", help="Force the first-run setup wizard")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from memdeck.server import run_server

    run_server(
        host=args.host,
        port=args.port,
        config_path=args.config,
        open_browser=not args.no_browser,
        force_setup=args.setup,
    )
    return 0
