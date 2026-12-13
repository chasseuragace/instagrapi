import argparse

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Instagram catalogue UI on this Mac.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run("local_catalogue_ui.app:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
