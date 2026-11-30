"""Command-line client for CycloneReady document ingestion."""

import argparse
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def request_api(url: str, token: str, method: str = "GET") -> dict:
    """Send an authenticated request to the CycloneReady API."""

    request = Request(
        url,
        method=method,
        headers={
            "X-Admin-Token": token,
            "Accept": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))

    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"API error: HTTP {exc.code}")
        print(body)
        raise SystemExit(1) from exc

    except URLError as exc:
        print(f"Could not connect to API: {exc.reason}")
        raise SystemExit(1) from exc


def watch_job(base_url: str, token: str, job_id: str, interval: float) -> None:
    """Poll an ingestion job until all items finish."""

    endpoint = f"{base_url}/v1/ingest/{job_id}"

    print(f"\nWatching job: {job_id}")

    while True:
        result = request_api(endpoint, token)

        counts = result.get("counts", {})

        queued = counts.get("queued", 0)
        processing = counts.get("processing", 0)
        completed = counts.get("completed", 0)
        dead = counts.get("dead", 0)

        print(
            f"Queued: {queued} | Processing: {processing} | Completed: {completed} | Dead: {dead}"
        )

        if queued == 0 and processing == 0:
            print("\nIngestion job finished.")
            break

        time.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start and monitor CycloneReady document ingestion."
    )

    parser.add_argument(
        "--url",
        default=os.getenv(
            "CYCLONEREADY_URL",
            "http://127.0.0.1:8000",
        ),
        help="API base URL",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of documents to ingest (1-2000)",
    )

    parser.add_argument(
        "--source",
        help="Filter documents by source, for example NDMA or IMD",
    )

    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry previously failed documents",
    )

    parser.add_argument(
        "--watch",
        action="store_true",
        help="Watch job progress after submitting",
    )

    parser.add_argument(
        "--every",
        type=float,
        default=5.0,
        help="Seconds between progress checks (default: 5)",
    )

    args = parser.parse_args()

    if not 1 <= args.limit <= 2000:
        parser.error("--limit must be between 1 and 2000")

    if args.every <= 0:
        parser.error("--every must be greater than zero")

    token = os.getenv("ADMIN_TOKEN")

    if not token:
        print("Error: ADMIN_TOKEN environment variable is not set.")
        raise SystemExit(1)

    base_url = args.url.rstrip("/")

    params = {
        "limit": args.limit,
        "retry_failed": str(args.retry_failed).lower(),
    }

    if args.source:
        params["source"] = args.source

    endpoint = f"{base_url}/v1/ingest?{urlencode(params)}"

    print(f"Connecting to: {base_url}")
    print(f"Requested limit: {args.limit}")

    result = request_api(endpoint, token, method="POST")

    print("\nIngestion response:")
    print(json.dumps(result, indent=2))

    job_id = result.get("job_id")

    if not job_id:
        print("\nNothing to ingest.")
        return

    if args.watch:
        watch_job(base_url, token, job_id, args.every)


if __name__ == "__main__":
    main()
