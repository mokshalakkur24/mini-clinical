"""Start the web page and query API:  python serve.py   (Ctrl+C stops it)"""
import argparse
import sys
import webbrowser
from pathlib import Path
from threading import Timer

import uvicorn

from pipeline.api import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Count-only web page and query API")
    parser.add_argument("--store", type=Path, default=Path("output/clinical.duckdb"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open the page by itself")
    args = parser.parse_args()
    if not args.store.is_file():
        sys.exit(f"{args.store} not found. Run the pipeline first: python run.py --data <folder>")
    address = f"http://127.0.0.1:{args.port}"
    app = create_app(args.store)
    print(f"Web page: {address}    API documentation: {address}/docs")
    if not args.no_browser:
        Timer(1.5, webbrowser.open, [address]).start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
