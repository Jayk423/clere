import os
import uvicorn


def main() -> None:
    host = os.environ.get("DASHBOARDS_HOST") or os.environ.get("INKYCAL_HOST") or "127.0.0.1"
    port = int(os.environ.get("DASHBOARDS_PORT") or os.environ.get("INKYCAL_PORT") or "8087")
    uvicorn.run("app.main:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
