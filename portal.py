#!/usr/bin/env python3
"""Start the local Podcast Shorts Factory LAN portal."""
import argparse

import uvicorn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1",
                        help="127.0.0.1 nur lokal; 0.0.0.0 für das vertrauenswürdige LAN")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    uvicorn.run("factory.portal:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
