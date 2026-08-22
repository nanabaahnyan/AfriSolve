# Performance testing — run with `pipenv run python performance_check.py`.
# Two parts: (1) DB query-count analysis per page, run in-process (no server needed);
# (2) a concurrent load test against the live dev server (start it first: `manage.py runserver`).
# Read-only throughout (GET requests only) — safe to run repeatedly, never writes to the database.
import os
import sys
import time
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'AfriSolve.settings')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
django.setup()

SERVER_URL = "http://127.0.0.1:8000"
QUERY_COUNT_WARN_THRESHOLD = 25


def run_query_count_analysis():
    from django.conf import settings
    from django.db import connection, reset_queries
    from django.test import Client
    from users.models import CustomUser
    from problems.models import Problem

    settings.DEBUG = True  # connection.queries only records when DEBUG is True
    client = Client()

    admin = CustomUser.objects.filter(role='admin').first()
    if not admin:
        print("No admin user found in the database - skipping query-count analysis "
              "(seed the database first, e.g. via users.docx's admin account).")
        return

    client.force_login(admin)
    problem = Problem.objects.filter(is_deleted=False).first()
    problem_id = problem.pk if problem else 0

    routes = [
        ("Dashboard (admin)", "/dashboard/"),
        ("Problems list (public)", "/problems/"),
        ("Problem detail", f"/problems/{problem_id}/"),
        ("Problem chat", f"/problems/{problem_id}/chat/"),
        ("Admin: Manage Users", "/users/admin/"),
        ("Admin: Manage Problems", "/problems/admin/"),
        ("Admin: Manage Escrows", "/problems/admin/escrows/"),
        ("Admin: Project Proposals", "/problems/admin/proposals/"),
        ("Admin: Analytics JSON", "/problems/admin/analytics/"),
        ("Notifications", "/notifications/"),
    ]

    print("=" * 78)
    print("PART 1 - Query count per page (run twice each; first run absorbs one-time")
    print("Django warm-up cost, second run's timing is the representative number)")
    print("=" * 78)
    print(f"{'Route':32} {'Status':7} {'Queries':8} {'Time(ms)':10}")
    print("-" * 65)

    for label, path in routes:
        client.get(path)  # warm-up request, discarded
        reset_queries()
        start = time.perf_counter()
        resp = client.get(path)
        elapsed = (time.perf_counter() - start) * 1000
        n_queries = len(connection.queries)
        flag = "  <-- possible N+1, check below" if n_queries > QUERY_COUNT_WARN_THRESHOLD else ""
        print(f"{label:32} {resp.status_code:<7} {n_queries:<8} {elapsed:<10.1f}{flag}")
        if n_queries > QUERY_COUNT_WARN_THRESHOLD:
            norm = [q['sql'].split('WHERE')[0][:80] for q in connection.queries]
            for sql, count in Counter(norm).most_common(3):
                if count > 2:
                    print(f"    x{count}: {sql}")
    print()


def run_load_test():
    try:
        import requests
    except ImportError:
        print("The 'requests' package is required for the load-test portion (already a project "
              "dependency - run this script via `pipenv run python performance_check.py`).")
        return

    def hit(path):
        start = time.perf_counter()
        try:
            r = requests.get(SERVER_URL + path, timeout=15)
            return (path, r.status_code, (time.perf_counter() - start) * 1000, None)
        except Exception as e:
            return (path, None, (time.perf_counter() - start) * 1000, str(e))

    routes = ["/", "/problems/", "/faq/", "/login/"] * 15  # 60 GET requests, public pages only

    print("=" * 78)
    print(f"PART 2 - Concurrent load test against {SERVER_URL} (20-way concurrency, 60 requests)")
    print("=" * 78)

    try:
        requests.get(SERVER_URL + "/", timeout=5)
    except Exception:
        print(f"Could not reach {SERVER_URL} - start the dev server first: "
              f"`pipenv run python manage.py runserver` (in another terminal), then re-run this script.")
        return

    results = []
    start_all = time.perf_counter()
    with ThreadPoolExecutor(max_workers=20) as ex:
        futures = [ex.submit(hit, p) for p in routes]
        for f in as_completed(futures):
            results.append(f.result())
    total_wall = time.perf_counter() - start_all

    times = [r[2] for r in results if r[1] == 200]
    errors = [r for r in results if r[1] != 200]

    print(f"Total wall time for {len(routes)} concurrent requests: {total_wall * 1000:.0f}ms")
    print(f"Successful (200): {len(times)}/{len(routes)}")
    if errors:
        print(f"Errors/non-200 ({len(errors)}):")
        for e in errors[:10]:
            print(f"  {e}")
    if times:
        times.sort()
        print(f"Latency (ms) - min={min(times):.1f} p50={statistics.median(times):.1f} "
              f"p90={times[int(len(times) * 0.9)]:.1f} max={max(times):.1f} mean={statistics.mean(times):.1f}")
        print()
        print("Note: manage.py runserver / Daphne in dev mode is not a production deployment - "
              "expect noticeably higher latency under concurrency than the single-request timings "
              "in Part 1. Re-run this against a production-style deployment before drawing "
              "conclusions about real-world capacity.")
    print()


if __name__ == "__main__":
    run_query_count_analysis()
    run_load_test()
