"""python -m src.web [--port 8765] [--no-open]"""

import argparse
import errno
import sys
import webbrowser

from .server import BIND_HOST, DEFAULT_PORT, make_server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.web",
        description="Local web UI for the Seeking Alpha sentiment pipeline.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-open", action="store_true",
                        help="Don't open a browser tab on start.")
    args = parser.parse_args(argv)

    try:
        httpd = make_server(args.port)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        print(
            f"Port {args.port} is already in use — most likely another "
            f"`python -m src.web` is still running.\n"
            f"Either use that one, or pick a different port with --port.",
            file=sys.stderr,
        )
        return 1
    url = f"http://{BIND_HOST}:{httpd.server_address[1]}/"

    print(f"Serving on {url}  (loopback only — not reachable from other machines)")
    print("Press Ctrl+C to stop.\n")
    if not args.no_open:
        webbrowser.open(url)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
