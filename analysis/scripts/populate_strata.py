#!/usr/bin/env python3
"""
OSCAR ICSE 2027 — Corpus Strata Population Script

Discovers and validates packages for three fan-in strata:
  - High fan-in (>50K dependents)
  - Medium fan-in (1K–50K dependents)
  - Low fan-in (<1K dependents)

Uses the deps.dev API to verify transitive dependent counts.

Usage:
    python populate_strata.py [--dry-run]
"""

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import httpx

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────

DEPS_DEV_BASE = "https://api.deps.dev"
ECOSYSTEM_MAP = {"npm": "NPM", "pypi": "PYPI"}
TIMEOUT = httpx.Timeout(15.0, connect=5.0)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent  # oscar-research-data-icse/
CORPUS_DIR = REPO_ROOT / "corpus"
STRATA_DIR = CORPUS_DIR / "strata"

# Fan-in thresholds (match the ICSME paper's hidden amplifier definition)
HIGH_FANIN_THRESHOLD = 50_000
MEDIUM_FANIN_MIN = 1_000
MEDIUM_FANIN_MAX = 50_000
LOW_FANIN_MAX = 1_000

# Target counts per stratum
TARGET_PER_STRATUM = 50
# Ecosystem split target: ~60% npm / ~40% PyPI
NPM_TARGET = 30
PYPI_TARGET = 20


# ── Candidate Package Pools ──────────────────────────────────────────────────
# These are curated candidate lists, larger than what we need.
# The script will verify fan-in via deps.dev and select the final set.

HIGH_FANIN_CANDIDATES_NPM = [
    # Well-known npm packages likely >50K dependents (not in inherited set)
    "tslib", "async", "readable-stream", "supports-color", "colors",
    "bluebird", "moment", "underscore", "graceful-fs", "mkdirp",
    "minimist", "which", "cross-spawn", "strip-ansi", "ansi-styles",
    "color-convert", "has-flag", "path-exists", "find-up", "resolve",
    "lru-cache", "source-map", "concat-map", "balanced-match",
    "brace-expansion", "string-width", "wrap-ansi", "cliui",
    "yallist", "isarray", "safe-buffer", "string_decoder",
    "once", "wrappy", "inflight", "p-locate", "p-limit",
    "is-fullwidth-code-point", "emoji-regex", "ansi-regex",
    "color-name", "escalade", "get-caller-file", "require-directory",
    "y18n", "yargs-parser", "hosted-git-info", "normalize-package-data",
    # Additional candidates to fill gap
    "glob-parent", "picomatch", "fill-range", "to-regex-range",
    "is-number", "micromatch", "braces", "fast-glob",
    "define-property", "isobject", "kind-of", "is-plain-object",
]

HIGH_FANIN_CANDIDATES_PYPI = [
    # Well-known PyPI packages likely >50K dependents (not in inherited set)
    "setuptools", "pip", "wheel", "numpy", "boto3",
    "packaging", "typing-extensions", "python-dateutil", "pyyaml", "cryptography",
    "attrs", "pillow", "pytest", "pandas", "scipy",
    "botocore", "s3transfer", "jmespath", "decorator", "pluggy",
    "pygments", "docutils", "filelock", "platformdirs", "tomli",
    "importlib-metadata", "zipp", "pyparsing", "grpcio", "protobuf",
    "colorama", "tqdm", "jsonschema", "pytz", "babel",
]

MEDIUM_FANIN_CANDIDATES_NPM = [
    # Mid-tier npm packages (1K–50K range expected)
    "dotenv", "cors", "helmet", "morgan", "multer",
    "jsonwebtoken", "bcrypt", "nodemailer", "passport", "socket.io",
    "cheerio", "puppeteer", "sharp", "bull", "ioredis",
    "knex", "sequelize", "typeorm", "mongoose", "redis",
    "pg", "mysql2", "sqlite3", "better-sqlite3", "node-fetch",
    "got", "superagent", "formidable", "busboy", "xml2js",
    "csv-parser", "fast-csv", "archiver", "tar", "unzipper",
    "chokidar", "rimraf", "fs-extra", "tmp", "ora",
    "inquirer", "prompts", "boxen", "meow", "execa",
    "nanoid", "short-uuid", "date-fns", "luxon", "dayjs",
    "marked", "markdown-it", "highlight.js", "prismjs", "turndown",
    "pino", "winston", "bunyan", "log4js", "loglevel",
    "zod", "joi", "yup", "ajv", "validator",
]

MEDIUM_FANIN_CANDIDATES_PYPI = [
    # Mid-tier PyPI packages (1K–50K range expected)
    "sqlalchemy", "celery", "django", "aiohttp", "tornado",
    "gunicorn", "uvicorn", "starlette", "redis", "pymongo",
    "psycopg2-binary", "mysqlclient", "elasticsearch", "boto", "paramiko",
    "lxml", "beautifulsoup4", "scrapy", "selenium", "playwright",
    "pillow", "opencv-python", "scikit-learn", "matplotlib", "seaborn",
    "black", "isort", "flake8", "mypy", "ruff",
    "sentry-sdk", "structlog", "loguru", "arrow", "pendulum",
    "marshmallow", "pydantic-settings", "python-dotenv", "toml", "rich",
    "tenacity", "cachetools", "more-itertools", "wrapt", "deprecated",
]

LOW_FANIN_CANDIDATES_NPM = [
    # Niche/emerging npm packages (<1K expected)
    "pdfkit", "canvas", "natural", "compromise", "sentiment",
    "pdf-lib", "docx", "exceljs", "xlsx-populate", "ical-generator",
    "node-cron", "agenda", "bottleneck", "limiter", "p-throttle",
    "ky", "undici", "ofetch", "bent", "phin",
    "keyv", "unstorage", "conf", "configstore", "rc",
    "hono", "itty-router", "worktop", "swr", "react-query",
    "zustand", "jotai", "valtio", "nanostores", "effector",
    "tsup", "unbuild", "pkgroll", "dts-bundle-generator", "api-extractor",
    "drizzle-orm", "kysely", "slonik", "zapatos", "pgtyped",
    "radash", "remeda", "ts-pattern", "neverthrow", "oxide.ts",
    "consola", "signale", "roarr", "bristol", "caterpillar",
    "nitropack", "h3", "listhen", "get-port", "portfinder",
    "defu", "unenv", "std-env", "pathe", "ufo",
]

LOW_FANIN_CANDIDATES_PYPI = [
    # Niche/emerging PyPI packages (<1K expected)
    "python-docx", "openpyxl", "reportlab", "weasyprint", "fpdf2",
    "schedule", "apscheduler", "rocketry", "huey", "dramatiq",
    "httptools", "orjson", "ujson", "msgpack", "cbor2",
    "typer", "questionary", "textual", "prompt-toolkit", "blessed",
    "polars", "duckdb", "ibis-framework", "vaex", "modin",
    "pyjwt", "authlib", "python-jose", "oauthlib", "itsdangerous",
    "hypothesis", "factory-boy", "faker", "mimesis", "polyfactory",
    "nox", "invoke", "doit", "taskipy", "poethepoet",
    "pendulum", "arrow", "delorean", "maya", "whenever",
    "stamina", "backoff", "retry", "retrying", "persistence",
    "respx", "vcrpy", "responses", "trustme", "moto",
    "result", "returns", "dry-python-returns", "option", "maybe",
]


# ── deps.dev API ──────────────────────────────────────────────────────────────

async def resolve_latest_version(client: httpx.AsyncClient, system: str, package_name: str) -> Optional[str]:
    """Resolve the default (latest) version of a package via deps.dev."""
    encoded = quote(package_name, safe="")
    url = f"{DEPS_DEV_BASE}/v3/systems/{system}/packages/{encoded}"
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
        for v in data.get("versions", []):
            if v.get("isDefault"):
                return v.get("versionKey", {}).get("version")
        if data.get("versions"):
            return data["versions"][-1].get("versionKey", {}).get("version")
    except Exception as e:
        logger.debug(f"  Failed to resolve version for {system}/{package_name}: {e}")
    return None


async def get_fan_in(client: httpx.AsyncClient, ecosystem: str, package_name: str, version: str) -> Optional[dict]:
    """Query deps.dev for dependent counts. Returns dict with total/direct/indirect or None."""
    system = ECOSYSTEM_MAP.get(ecosystem)
    if not system:
        return None

    if not version or version == "latest":
        version = await resolve_latest_version(client, system, package_name)
        if not version:
            return None

    encoded_pkg = quote(package_name, safe="")
    encoded_ver = quote(version, safe="")
    url = f"{DEPS_DEV_BASE}/v3alpha/systems/{system}/packages/{encoded_pkg}/versions/{encoded_ver}:dependents"

    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
        return {
            "version": version,
            "total_dependents": data.get("dependentCount", 0),
            "direct_dependents": data.get("directDependentCount", 0),
            "indirect_dependents": data.get("indirectDependentCount", 0),
        }
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            logger.debug(f"  Not found: {ecosystem}/{package_name}@{version}")
        else:
            logger.warning(f"  HTTP error for {ecosystem}/{package_name}@{version}: {e}")
    except Exception as e:
        logger.debug(f"  Failed: {ecosystem}/{package_name}@{version}: {e}")
    return None


# ── Core Logic ────────────────────────────────────────────────────────────────

def load_inherited_names() -> set:
    """Load the inherited corpus names to exclude from new strata."""
    inherited_path = STRATA_DIR / "inherited.json"
    with open(inherited_path) as f:
        data = json.load(f)
    return {f"{p['ecosystem']}:{p['name']}" for p in data["packages"]}


async def discover_stratum(
    candidates_npm: list[str],
    candidates_pypi: list[str],
    inherited: set,
    min_fanin: int,
    max_fanin: int,
    stratum_name: str,
    npm_target: int = NPM_TARGET,
    pypi_target: int = PYPI_TARGET,
) -> list[dict]:
    """
    Query deps.dev for each candidate, filter by fan-in range,
    and select up to target count per ecosystem.
    """
    results = []
    npm_found = []
    pypi_found = []

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        # Process npm candidates
        logger.info(f"[{stratum_name}] Querying {len(candidates_npm)} npm candidates...")
        for name in candidates_npm:
            key = f"npm:{name}"
            if key in inherited:
                logger.debug(f"  Skipping {name} (in inherited set)")
                continue

            fan_in_data = await get_fan_in(client, "npm", name, "latest")
            if not fan_in_data:
                continue

            total = fan_in_data["total_dependents"]
            if min_fanin <= total <= max_fanin:
                npm_found.append({
                    "ecosystem": "npm",
                    "name": name,
                    "version": fan_in_data["version"],
                    "stratum": stratum_name,
                    "fan_in": total,
                    "direct_dependents": fan_in_data["direct_dependents"],
                    "indirect_dependents": fan_in_data["indirect_dependents"],
                })
                logger.info(f"  ✓ npm/{name}@{fan_in_data['version']} — fan-in: {total:,}")
            else:
                logger.debug(f"  ✗ npm/{name} — fan-in: {total:,} (out of range [{min_fanin:,}, {max_fanin:,}])")

            # Rate limiting: be polite to deps.dev
            await asyncio.sleep(0.3)

        # Process PyPI candidates
        logger.info(f"[{stratum_name}] Querying {len(candidates_pypi)} PyPI candidates...")
        for name in candidates_pypi:
            key = f"pypi:{name}"
            if key in inherited:
                logger.debug(f"  Skipping {name} (in inherited set)")
                continue

            fan_in_data = await get_fan_in(client, "pypi", name, "latest")
            if not fan_in_data:
                continue

            total = fan_in_data["total_dependents"]
            if min_fanin <= total <= max_fanin:
                pypi_found.append({
                    "ecosystem": "pypi",
                    "name": name,
                    "version": fan_in_data["version"],
                    "stratum": stratum_name,
                    "fan_in": total,
                    "direct_dependents": fan_in_data["direct_dependents"],
                    "indirect_dependents": fan_in_data["indirect_dependents"],
                })
                logger.info(f"  ✓ pypi/{name}@{fan_in_data['version']} — fan-in: {total:,}")
            else:
                logger.debug(f"  ✗ pypi/{name} — fan-in: {total:,} (out of range [{min_fanin:,}, {max_fanin:,}])")

            await asyncio.sleep(0.3)

    # Sort by fan-in descending and select
    npm_found.sort(key=lambda x: x["fan_in"], reverse=True)
    pypi_found.sort(key=lambda x: x["fan_in"], reverse=True)

    results = npm_found[:npm_target] + pypi_found[:pypi_target]

    logger.info(
        f"[{stratum_name}] Found {len(npm_found)} npm + {len(pypi_found)} PyPI candidates. "
        f"Selected {len(results)}/{TARGET_PER_STRATUM}."
    )

    return results


async def main(dry_run: bool = False):
    logger.info("=" * 60)
    logger.info("OSCAR ICSE 2027 — Corpus Strata Population")
    logger.info("=" * 60)

    inherited = load_inherited_names()
    logger.info(f"Loaded {len(inherited)} inherited packages to exclude.\n")

    # ── High fan-in stratum ───────────────────────────────────────────────
    high_fanin = await discover_stratum(
        candidates_npm=HIGH_FANIN_CANDIDATES_NPM,
        candidates_pypi=HIGH_FANIN_CANDIDATES_PYPI,
        inherited=inherited,
        min_fanin=HIGH_FANIN_THRESHOLD,
        max_fanin=999_999_999,  # no upper bound
        stratum_name="high-fanin",
    )

    # ── Medium fan-in stratum ─────────────────────────────────────────────
    medium_fanin = await discover_stratum(
        candidates_npm=MEDIUM_FANIN_CANDIDATES_NPM,
        candidates_pypi=MEDIUM_FANIN_CANDIDATES_PYPI,
        inherited=inherited,
        min_fanin=MEDIUM_FANIN_MIN,
        max_fanin=MEDIUM_FANIN_MAX,
        stratum_name="medium-fanin",
    )

    # ── Low fan-in stratum ────────────────────────────────────────────────
    low_fanin = await discover_stratum(
        candidates_npm=LOW_FANIN_CANDIDATES_NPM,
        candidates_pypi=LOW_FANIN_CANDIDATES_PYPI,
        inherited=inherited,
        min_fanin=0,
        max_fanin=LOW_FANIN_MAX,
        stratum_name="low-fanin",
    )

    # ── Summary ───────────────────────────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("SUMMARY")
    logger.info("=" * 60)
    logger.info(f"  High fan-in:   {len(high_fanin)}/{TARGET_PER_STRATUM}")
    logger.info(f"  Medium fan-in: {len(medium_fanin)}/{TARGET_PER_STRATUM}")
    logger.info(f"  Low fan-in:    {len(low_fanin)}/{TARGET_PER_STRATUM}")
    logger.info(f"  TOTAL NEW:     {len(high_fanin) + len(medium_fanin) + len(low_fanin)}")
    logger.info(f"  + Inherited:   {len(inherited)}")
    logger.info(f"  GRAND TOTAL:   {len(high_fanin) + len(medium_fanin) + len(low_fanin) + len(inherited)}")

    if dry_run:
        logger.info("\n[DRY RUN] No files written.")
        return

    # ── Write strata files ────────────────────────────────────────────────
    STRATA_DIR.mkdir(parents=True, exist_ok=True)

    for stratum_name, packages in [
        ("high-fanin", high_fanin),
        ("medium-fanin", medium_fanin),
        ("low-fanin", low_fanin),
    ]:
        out_path = STRATA_DIR / f"{stratum_name}.json"
        output = {
            "_comment": f"OSCAR ICSE 2027 — {stratum_name} stratum",
            "_generated": "auto-populated via populate_strata.py",
            "_count": len(packages),
            "packages": packages,
        }
        with open(out_path, "w") as f:
            json.dump(output, f, indent=2)
        logger.info(f"  Wrote {out_path} ({len(packages)} packages)")

    # ── Update main corpus definition ─────────────────────────────────────
    corpus_path = CORPUS_DIR / "corpus-definition.json"
    with open(corpus_path) as f:
        corpus = json.load(f)

    # Remove any existing non-inherited packages
    corpus["packages"] = [p for p in corpus["packages"] if p.get("stratum") == "inherited"]

    # Add new strata
    for pkg in high_fanin + medium_fanin + low_fanin:
        corpus["packages"].append({
            "ecosystem": pkg["ecosystem"],
            "name": pkg["name"],
            "version": pkg["version"],
            "stratum": pkg["stratum"],
            "fan_in": pkg["fan_in"],
        })

    # Update stratum status
    for s in corpus["sampling_strategy"]["strata"]:
        if s["name"] == "high-fanin":
            s["status"] = "complete" if len(high_fanin) >= TARGET_PER_STRATUM else f"partial ({len(high_fanin)}/{TARGET_PER_STRATUM})"
        elif s["name"] == "medium-fanin":
            s["status"] = "complete" if len(medium_fanin) >= TARGET_PER_STRATUM else f"partial ({len(medium_fanin)}/{TARGET_PER_STRATUM})"
        elif s["name"] == "low-fanin":
            s["status"] = "complete" if len(low_fanin) >= TARGET_PER_STRATUM else f"partial ({len(low_fanin)}/{TARGET_PER_STRATUM})"

    with open(corpus_path, "w") as f:
        json.dump(corpus, f, indent=2)
    logger.info(f"  Updated {corpus_path} ({len(corpus['packages'])} total packages)")

    logger.info("\nDone! Review the generated files in corpus/strata/")


if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv
    asyncio.run(main(dry_run=dry_run))
