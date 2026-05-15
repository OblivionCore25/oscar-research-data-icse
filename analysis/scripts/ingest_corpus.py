#!/usr/bin/env python3
"""
OSCAR ICSE 2027 — Batch Corpus Ingestion Script

Ingests all packages from the ICSE corpus definition into both OSCAR observatories:
  1. Dependency Observatory (port 8000) — transitive graph + enrichment
  2. Method Observatory (port 8001)     — AST call graph + metrics

Supports:
  - Stratum filtering (--stratum high-fanin)
  - Resume from index (--start-from N)
  - Skip already-ingested packages (--skip-existing)
  - Skip inherited stratum (--skip-inherited, since they're already in ICSME data)
  - Independent skip for each observatory (--skip-dep, --skip-method)

Usage:
    python ingest_corpus.py                          # Ingest all 195 packages
    python ingest_corpus.py --skip-inherited         # Only new strata (145 packages)
    python ingest_corpus.py --stratum high-fanin     # Only high fan-in stratum
    python ingest_corpus.py --skip-existing          # Resume interrupted run
    python ingest_corpus.py --dry-run                # Preview without ingesting

Prerequisites:
    pip install httpx
    Both OSCAR services running on ports 8000 and 8001
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("oscar-icse-ingest")

DEFAULT_DEP_URL = "http://127.0.0.1:8000"
DEFAULT_METHOD_URL = "http://127.0.0.1:8001"

# Ingestion can take a while (npm tarball download + AST parsing)
INGEST_TIMEOUT = httpx.Timeout(120.0, connect=10.0)
# Graph resolution can also be slow for deep trees
GRAPH_TIMEOUT = httpx.Timeout(180.0, connect=10.0)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent  # oscar-research-data-icse/
CORPUS_PATH = REPO_ROOT / "corpus" / "corpus-definition.json"
LOG_DIR = REPO_ROOT / "analysis" / "logs"


def normalize_slug(package_name: str, ecosystem: str) -> str:
    """Match the method observatory slug normalization."""
    slug = package_name.replace("@", "").replace("/", "__")
    if ecosystem.lower() == "pypi":
        slug = slug.lower()
    return slug


def is_already_ingested_method(client: httpx.Client, slug: str) -> bool:
    """Check if a project is already in the method observatory."""
    try:
        r = client.get(f"/methods/{slug}", timeout=10.0)
        return r.status_code == 200
    except Exception:
        return False


def is_already_ingested_dep(client: httpx.Client, eco: str, name: str, version: str) -> bool:
    """Check if a package is already in the dependency observatory."""
    try:
        r = client.get(f"/packages", params={"ecosystem": eco, "q": name, "limit": 50}, timeout=10.0)
        if r.status_code == 200:
            data = r.json()
            for pkg in data.get("packages", []):
                if pkg.get("name") == name and pkg.get("version") == version:
                    return True
        return False
    except Exception:
        return False


def ingest_dependency_observatory(
    client: httpx.Client, eco: str, name: str, version: str
) -> dict:
    """
    Trigger dependency ingestion via GET /packages/{eco}/{name}/{ver}.
    The Dependency Observatory auto-ingests when you query package details.
    """
    result = {"ecosystem": eco, "package": name, "version": version}

    # Step 1: Fetch package details (auto-ingests + resolves transitive graph)
    try:
        r = client.get(
            f"/packages/{eco}/{name}/{version}",
            timeout=GRAPH_TIMEOUT,
        )
        if r.status_code == 200:
            data = r.json()
            metrics = data.get("metrics", {})
            result["dep_status"] = "ok"
            result["blast_radius"] = metrics.get("blastRadius", 0)
            result["transitive_depth"] = metrics.get("transitiveDepth", 0)
            result["fan_in_local"] = metrics.get("fanIn", 0)
            result["fan_out"] = metrics.get("fanOut", 0)
            result["bottleneck_score"] = metrics.get("bottleneckScore", 0)
        else:
            result["dep_status"] = f"error_{r.status_code}"
            result["dep_error"] = r.text[:200]
            return result
    except httpx.TimeoutException:
        result["dep_status"] = "timeout"
        return result
    except Exception as e:
        result["dep_status"] = "error"
        result["dep_error"] = str(e)[:200]
        return result

    # Step 2: Trigger enrichment (global fan-in, scorecard, etc.)
    try:
        r = client.get(
            f"/analytics/enrich/{eco}/{name}/{version}",
            timeout=60.0,
        )
        if r.status_code == 200:
            data = r.json()
            result["enrichment_status"] = "ok"
            result["global_fan_in"] = data.get("globalFanIn")
            result["scorecard_score"] = data.get("scorecardScore")
        else:
            result["enrichment_status"] = f"error_{r.status_code}"
    except Exception as e:
        result["enrichment_status"] = f"error: {str(e)[:100]}"

    return result


def ingest_method_observatory(
    client: httpx.Client, eco: str, name: str, version: str
) -> dict:
    """
    Trigger method-level analysis via auto-ingest endpoint.
    """
    result = {"ecosystem": eco, "package": name, "version": version}

    try:
        params = {}
        if eco.lower() == "pypi":
            params["version"] = version

        r = client.post(
            f"/methods/ingest/{eco}/{name}",
            params=params,
            timeout=INGEST_TIMEOUT,
        )
        if r.status_code == 200:
            data = r.json()
            result["method_status"] = "ok"
            result["slug"] = data.get("project_slug", "")
            result["is_meta_package"] = data.get("is_meta_package", False)
        else:
            result["method_status"] = f"error_{r.status_code}"
            result["method_error"] = r.text[:200]
    except httpx.TimeoutException:
        result["method_status"] = "timeout"
    except Exception as e:
        result["method_status"] = "error"
        result["method_error"] = str(e)[:200]

    # Step 2: Fetch method metadata to record stats
    slug = normalize_slug(name, eco)
    try:
        r = client.get(f"/methods/{slug}", timeout=15.0)
        if r.status_code == 200:
            data = r.json()
            result["method_count"] = data.get("method_count", 0)
            result["file_count"] = data.get("file_count", 0)
            result["edge_count"] = data.get("edge_count", 0)
    except Exception:
        pass

    # Step 3: Trigger git profile analysis
    try:
        r = client.post(
            f"/methods/git-profile/{eco}/{name}",
            params={"version": version} if eco.lower() == "pypi" else {},
            timeout=INGEST_TIMEOUT,
        )
        if r.status_code == 200:
            result["git_status"] = "ok"
        else:
            result["git_status"] = f"error_{r.status_code}"
    except httpx.TimeoutException:
        result["git_status"] = "timeout"
    except Exception as e:
        result["git_status"] = f"error: {str(e)[:100]}"

    return result


def main():
    parser = argparse.ArgumentParser(description="OSCAR ICSE 2027 Corpus Ingestion")
    parser.add_argument("--corpus", default=str(CORPUS_PATH), help="Path to corpus JSON")
    parser.add_argument("--dep-url", default=DEFAULT_DEP_URL, help="Dependency Observatory URL")
    parser.add_argument("--method-url", default=DEFAULT_METHOD_URL, help="Method Observatory URL")
    parser.add_argument("--skip-dep", action="store_true", help="Skip dependency observatory ingestion")
    parser.add_argument("--skip-method", action="store_true", help="Skip method observatory ingestion")
    parser.add_argument("--skip-existing", action="store_true", help="Skip packages already ingested")
    parser.add_argument("--skip-inherited", action="store_true", help="Skip the inherited (ICSME) stratum")
    parser.add_argument("--stratum", type=str, default=None, help="Only process packages from this stratum")
    parser.add_argument("--start-from", type=int, default=0, help="Start from Nth package (0-indexed)")
    parser.add_argument("--limit", type=int, default=None, help="Max packages to process")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be ingested")
    args = parser.parse_args()

    # Load corpus
    corpus_path = Path(args.corpus)
    if not corpus_path.exists():
        logger.error(f"Corpus file not found: {corpus_path}")
        sys.exit(1)

    with open(corpus_path) as f:
        corpus = json.load(f)
    packages = corpus["packages"]
    logger.info(f"Loaded {len(packages)} packages from {corpus_path}")

    # Apply filters
    if args.skip_inherited:
        packages = [p for p in packages if p.get("stratum") != "inherited"]
        logger.info(f"  After removing inherited: {len(packages)} packages")

    if args.stratum:
        packages = [p for p in packages if p.get("stratum") == args.stratum]
        logger.info(f"  Filtered to stratum '{args.stratum}': {len(packages)} packages")

    if args.start_from > 0:
        packages = packages[args.start_from:]
        logger.info(f"  Starting from index {args.start_from}: {len(packages)} packages remaining")

    if args.limit:
        packages = packages[:args.limit]
        logger.info(f"  Limited to {len(packages)} packages")

    # Print stratum breakdown
    strata_counts = {}
    for p in packages:
        s = p.get("stratum", "unknown")
        strata_counts[s] = strata_counts.get(s, 0) + 1
    for s, c in sorted(strata_counts.items()):
        logger.info(f"  Stratum '{s}': {c} packages")

    if args.dry_run:
        for i, pkg in enumerate(packages):
            eco, name = pkg["ecosystem"], pkg["name"]
            ver = pkg["version"]
            stratum = pkg.get("stratum", "?")
            fan_in = pkg.get("fan_in", "?")
            logger.info(f"  [{i:3d}] {eco}/{name}@{ver}  stratum={stratum}  fan_in={fan_in}")
        logger.info(f"\nDry run complete. {len(packages)} packages would be ingested.")
        return

    # Create clients
    dep_client = httpx.Client(base_url=args.dep_url, timeout=INGEST_TIMEOUT)
    method_client = httpx.Client(base_url=args.method_url, timeout=INGEST_TIMEOUT)

    # Verify connectivity
    if not args.skip_dep:
        try:
            h = dep_client.get("/health")
            assert h.status_code == 200
            logger.info("✅ Dependency Observatory connected")
        except Exception as e:
            logger.error(f"❌ Cannot reach Dependency Observatory at {args.dep_url}: {e}")
            sys.exit(1)

    if not args.skip_method:
        try:
            h = method_client.get("/health")
            assert h.status_code == 200
            logger.info("✅ Method Observatory connected")
        except Exception as e:
            logger.error(f"❌ Cannot reach Method Observatory at {args.method_url}: {e}")
            sys.exit(1)

    # ── Ingest loop ──
    results = []
    counters = {
        "dep_ok": 0, "dep_fail": 0, "dep_skip": 0,
        "method_ok": 0, "method_fail": 0, "method_skip": 0,
    }
    start_time = time.time()

    for i, pkg in enumerate(packages, 1):
        eco = pkg["ecosystem"]
        name = pkg["name"]
        version = pkg["version"]
        stratum = pkg.get("stratum", "unknown")
        fan_in = pkg.get("fan_in", "?")
        slug = normalize_slug(name, eco)

        logger.info(f"\n{'═' * 65}")
        logger.info(f"[{i}/{len(packages)}] {eco}/{name}@{version}  (stratum={stratum}, fan_in={fan_in})")
        logger.info(f"{'═' * 65}")

        row = {
            "index": i,
            "ecosystem": eco,
            "package": name,
            "version": version,
            "stratum": stratum,
            "fan_in": fan_in,
            "slug": slug,
        }

        # ── Dependency Observatory ──
        if not args.skip_dep:
            if args.skip_existing and is_already_ingested_dep(dep_client, eco, name, version):
                logger.info("  ⏭️  Dep Observatory: already ingested")
                row["dep_status"] = "skipped"
                counters["dep_skip"] += 1
            else:
                t0 = time.time()
                dep_result = ingest_dependency_observatory(dep_client, eco, name, version)
                elapsed = time.time() - t0
                row.update(dep_result)
                row["dep_elapsed_s"] = round(elapsed, 1)

                status = dep_result.get("dep_status", "unknown")
                if status == "ok":
                    counters["dep_ok"] += 1
                    fi = dep_result.get("global_fan_in", "?")
                    logger.info(f"  ✅ Dep Observatory: ok ({elapsed:.1f}s, global_fan_in={fi})")
                else:
                    counters["dep_fail"] += 1
                    logger.warning(f"  ❌ Dep Observatory: {status} ({elapsed:.1f}s)")

        # ── Method Observatory ──
        if not args.skip_method:
            if args.skip_existing and is_already_ingested_method(method_client, slug):
                logger.info("  ⏭️  Method Observatory: already ingested")
                row["method_status"] = "skipped"
                counters["method_skip"] += 1
            else:
                t0 = time.time()
                method_result = ingest_method_observatory(method_client, eco, name, version)
                elapsed = time.time() - t0
                row.update(method_result)
                row["method_elapsed_s"] = round(elapsed, 1)

                status = method_result.get("method_status", "unknown")
                if status == "ok":
                    counters["method_ok"] += 1
                    mc = method_result.get("method_count", "?")
                    logger.info(f"  ✅ Method Observatory: ok ({elapsed:.1f}s, methods={mc})")
                else:
                    counters["method_fail"] += 1
                    logger.warning(f"  ❌ Method Observatory: {status} ({elapsed:.1f}s)")

        results.append(row)

        # Progress ETA
        elapsed_total = time.time() - start_time
        avg_per_pkg = elapsed_total / i
        remaining = (len(packages) - i) * avg_per_pkg
        logger.info(f"  ⏱️  Avg: {avg_per_pkg:.1f}s/pkg, ETA: {remaining/60:.0f} min remaining")

    elapsed_total = time.time() - start_time

    # ── Save ingestion log ──
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = LOG_DIR / f"ingestion_{timestamp}.json"
    with open(log_path, "w") as f:
        json.dump({
            "metadata": {
                "timestamp": timestamp,
                "total_packages": len(packages),
                "elapsed_seconds": round(elapsed_total, 1),
                "args": vars(args),
            },
            "results": results,
        }, f, indent=2, default=str)

    # ── Summary ──
    dep_client.close()
    method_client.close()

    logger.info(f"\n{'═' * 65}")
    logger.info("INGESTION COMPLETE")
    logger.info(f"{'═' * 65}")
    logger.info(f"  Total packages:       {len(packages)}")
    logger.info(f"  Dep Observatory:      {counters['dep_ok']} ok, {counters['dep_fail']} failed, {counters['dep_skip']} skipped")
    logger.info(f"  Method Observatory:   {counters['method_ok']} ok, {counters['method_fail']} failed, {counters['method_skip']} skipped")
    logger.info(f"  Total time:           {elapsed_total:.0f}s ({elapsed_total/60:.1f} min)")
    logger.info(f"  Ingestion log:        {log_path}")

    # Exit with error code if there were failures
    total_failures = counters["dep_fail"] + counters["method_fail"]
    if total_failures > 0:
        logger.warning(f"\n⚠️  {total_failures} failures detected. Review the log and re-run with --skip-existing to retry.")
        sys.exit(1)


if __name__ == "__main__":
    main()
