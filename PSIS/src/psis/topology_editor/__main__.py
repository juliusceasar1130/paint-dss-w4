"""Run the installed editor on its local loopback address."""

import argparse
from pathlib import Path

import uvicorn

from .app import create_app


def _port(raw: str) -> int:
    try:
        port = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be an integer from 1 to 65535")
    return port


def main() -> None:
    parser = argparse.ArgumentParser(description="PSIS local process model editor")
    parser.add_argument("--model-root", required=True, type=Path)
    parser.add_argument("--device-config", required=True, type=Path)
    parser.add_argument("--plc-names", default=None, type=Path,
                        help="optional read-only PLC name artifact for display annotations")
    parser.add_argument("--port", default=8765, type=_port)
    args = parser.parse_args()
    app = create_app(args.model_root, args.device_config, port=args.port, plc_names=args.plc_names)
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
