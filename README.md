# OSCAR Research Data — ICSE 2027

Replication package for: **"Cross-Level Risk Propagation: Bridging Method-Level Architecture with Ecosystem-Level Dependency Analysis"**

> **Relationship to prior work:** This study extends a preliminary vision paper (ICSME 2026 NIER) with a substantially larger corpus (200 packages vs. 50), stratified sampling across fan-in strata, statistical significance testing, and an ablation study. The prior corpus is included as a labeled subset (`stratum: inherited`) for reproducibility. The original replication package is preserved separately at `oscar-research-data/`.

## Corpus Design

The evaluation corpus consists of **200 packages** across npm and PyPI, selected using a **stratified sampling** strategy to ensure representative coverage of the fan-in distribution:

| Stratum | Fan-in Range | Target | Ecosystem Split | Selection Method |
|---|---|---|---|---|
| **Inherited** | mixed | 50 | 35 npm / 15 PyPI | Original ICSME corpus (unchanged) |
| **High fan-in** | >50K dependents | 50 | ~30 npm / ~20 PyPI | Top-depended packages not in inherited set |
| **Medium fan-in** | 1K–50K dependents | 50 | ~30 npm / ~20 PyPI | Stratified random from deps.dev |
| **Low fan-in** | <1K dependents | 50 | ~30 npm / ~20 PyPI | Random sample from registry |

### Selection Criteria

- **Exclusion**: packages already in the inherited set, deprecated packages, packages with no published source code
- **Fan-in source**: deps.dev transitive reverse-dependency count (point-in-time snapshot)
- **Version**: latest stable release at corpus freeze date
- **Language constraint**: JavaScript/TypeScript (npm) and Python (PyPI) — matching OSCAR's static analysis support

## Directory Structure

```
oscar-research-data-icse/
├── corpus/                         # Corpus definitions
│   ├── corpus-definition.json      # All 200 packages with metadata
│   └── strata/                     # Per-stratum package lists
│       ├── inherited.json          # 50 packages from ICSME
│       ├── high-fanin.json         # 50 new high fan-in packages
│       ├── medium-fanin.json       # 50 new medium fan-in packages
│       └── low-fanin.json          # 50 new low fan-in packages
├── exports/                        # Pipeline output data
│   ├── method-hotspots/            # Per-package top-N method exports
│   ├── dependency-graphs/          # Resolved dependency trees
│   └── clr-rankings/              # Cross-level risk computations
├── ground-truth/                   # Evaluation ground truth
│   ├── cve-advisories/            # Expanded CVE advisory set
│   ├── patch-mining/              # Mined function names from fix diffs
│   └── manual-validation/         # Manual annotation for precision
├── analysis/                       # Reproducible analysis
│   ├── scripts/                   # Data processing and analysis
│   ├── statistical-tests/         # Significance tests, CIs
│   └── ablation/                  # Component ablation results
└── figures/                        # Generated figures for paper
```

## Reproduction

### Prerequisites

- OSCAR Dependency Observatory (running locally or via Docker)
- OSCAR Method Observatory (running locally or via Docker)
- Python 3.11+ with dependencies: `httpx`, `pandas`, `scipy`, `numpy`

### Steps

```bash
# 1. Ingest all 200 packages
python analysis/scripts/ingest_corpus.py

# 2. Export method hotspots and dependency graphs
python analysis/scripts/export_research_data.py

# 3. Mine CVE patches
python analysis/scripts/mine_cve_patches.py

# 4. Run analysis and produce figures
python analysis/scripts/analyze_experiments.py
```

## Data Freeze

- **Corpus freeze date**: TBD (to be set when ingestion begins)
- **deps.dev snapshot date**: TBD
- **OSV snapshot date**: TBD

## License

CC BY 4.0
