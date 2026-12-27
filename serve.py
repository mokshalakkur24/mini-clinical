"""Start the query API:  python serve.py   then open http://127.0.0.1:8000/docs"""
import argparse
import sys
from pathlib import Path

import uvicorn

from pipeline.api import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Count-only query API")
    parser.add_argument("--store", type=Path, default=Path("output/clinical.duckdb"))
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not args.store.is_file():
        sys.exit(f"{args.store} not found. Run the pipeline first: python run.py --data <folder>")
    uvicorn.run(create_app(args.store), host="127.0.0.1", port=args.port)
