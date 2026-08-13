#!/usr/bin/env python3
"""
Filter candidate beta-AMPs against known beta-AMPs using CD-HIT-2D.

Pipeline
--------
1. Read the two Excel files (known + candidate beta-AMPs).
2. Write temporary FASTA (.faa) files.
3. Run cd-hit-2d to filter out candidates too similar to a known one.
4. Score EVERY candidate vs ALL knowns (identity + coverage), using the same
   identity convention CD-HIT uses (identical residues / shorter length).
5. Final decision per candidate:
     - removed by CD-HIT            -> not in cd-hit-2d's output
     - removed by cross-check       -> CD-HIT kept it, but it is >= identity AND
                                       >= coverage to a known (a CD-HIT miss on
                                       short peptides that its k-mer filter slips)
     - kept (truly novel)           -> survived both
6. Write result spreadsheets (kept survivors with the full % table + removed
   candidates annotated with why they were removed).

CD-HIT does the primary filtering; the pairwise cross-check catches the
near-duplicates CD-HIT's heuristic misses on short sequences.
Run with:  python filter_candidates.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import openpyxl
from Bio.Align import PairwiseAligner
from openpyxl import Workbook

# --------------------------------------------------------------------------- #
# Configuration  (edit these to change the filtering cutoffs)
# --------------------------------------------------------------------------- #
PROJECT_DIR = Path(__file__).resolve().parent

KNOWN_XLSX = PROJECT_DIR / "known_beta_AMPs.xlsx"
CANDIDATE_XLSX = PROJECT_DIR / "candidate_beta_AMPs.xlsx"

WORK_DIR = PROJECT_DIR / "cdhit_work"          # holds the temporary .faa files
KEPT_XLSX = PROJECT_DIR / "candidates_kept.xlsx"
REMOVED_XLSX = PROJECT_DIR / "candidates_removed.xlsx"

CD_HIT_2D = "cd-hit-2d"                         # binary on PATH (/usr/bin/cd-hit-2d)

IDENTITY_THRESHOLD = 0.80    # -c : remove candidate if >= this identity to a known
COVERAGE_SHORTER = 0.90      # -aS: match must span >= this fraction of shorter seq
WORD_LENGTH = 5              # -n : must be 5 for -c 0.80 (CD-HIT requirement)
MIN_LENGTH = 4              # -l : sequences this short or shorter are thrown away
                            #      (default 10 would silently drop our 10-mers)

STANDARD_AA = set("ACDEFGHIKLMNPQRSTVWY")


def word_length_for(identity: float) -> int:
    """
    CD-HIT's required -n for a given -c. At the module default of 0.80 this
    returns WORD_LENGTH (5), so the CLI path is unchanged.
    """
    if identity >= 0.7:
        return 5
    if identity >= 0.6:
        return 4
    if identity >= 0.5:
        return 3
    if identity >= 0.4:
        return 2
    raise ValueError("cd-hit-2d cannot run below 40% identity (-c 0.4)")


# --------------------------------------------------------------------------- #
# Stage 1 - read sequences from the Excel files
# --------------------------------------------------------------------------- #
def _find_column(header: tuple, *keywords: str) -> int:
    """Return the index of the first header cell containing any keyword."""
    for idx, cell in enumerate(header):
        if cell is None:
            continue
        text = str(cell).strip().lower()
        if any(kw in text for kw in keywords):
            return idx
    raise ValueError(f"No column matching {keywords} in header {header}")


def _clean_sequence(raw: str) -> str:
    """Uppercase, drop whitespace, and flag non-standard residues."""
    seq = "".join(str(raw).split()).upper()
    unknown = set(seq) - STANDARD_AA
    if unknown:
        print(f"  ! sequence has non-standard residues {sorted(unknown)}: {seq}")
    return seq


def _read_rows(path: Path) -> tuple[tuple, list[tuple]]:
    """Return (header, data_rows) from the first worksheet of an xlsx file."""
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = [r for r in workbook.active.iter_rows(values_only=True) if any(r)]
    workbook.close()
    return rows[0], rows[1:]


def load_known(path: Path) -> list[dict]:
    """Load known beta-AMPs as [{name, seq}, ...]."""
    header, data = _read_rows(path)
    name_col = _find_column(header, "name", "family")
    seq_col = _find_column(header, "seq")
    known = []
    for row in data:
        name = str(row[name_col]).strip()
        seq = _clean_sequence(row[seq_col])
        if name and seq:
            known.append({"name": name, "seq": seq})
    return known


def load_candidates(path: Path) -> list[dict]:
    """Load candidates as [{sn, id, name, seq}, ...] keyed by the unique S.N."""
    header, data = _read_rows(path)
    sn_col = _find_column(header, "s.n", "s.n.", "sn")
    id_col = _find_column(header, "id")
    name_col = _find_column(header, "name")
    seq_col = _find_column(header, "seq")
    candidates = []
    for row in data:
        sn = str(row[sn_col]).strip()
        seq = _clean_sequence(row[seq_col])
        if sn and seq:
            candidates.append(
                {
                    "sn": sn,
                    "id": str(row[id_col]).strip() if row[id_col] is not None else "",
                    "name": str(row[name_col]).strip() if row[name_col] is not None else "",
                    "seq": seq,
                }
            )
    return candidates


# --------------------------------------------------------------------------- #
# Stage 2 - write FASTA (.faa) files
# --------------------------------------------------------------------------- #
def write_fasta(records: list[tuple[str, str]], path: Path) -> None:
    """Write [(header_id, sequence), ...] to a FASTA file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        for header_id, seq in records:
            handle.write(f">{header_id}\n{seq}\n")


# --------------------------------------------------------------------------- #
# Stage 3 - run CD-HIT-2D
# --------------------------------------------------------------------------- #
def build_cd_hit_cmd(
    known_faa: Path,
    cand_faa: Path,
    out_faa: Path,
    identity: float = IDENTITY_THRESHOLD,
    coverage: float = COVERAGE_SHORTER,
    min_length: int = MIN_LENGTH,
    word_length: int | None = None,
) -> list[str]:
    """
    Build the cd-hit-2d argv. Split out of run_cd_hit_2d so callers (the web UI)
    can display the exact command without running it. With the module defaults
    this produces the identical argv the CLI has always used.
    """
    if word_length is None:
        word_length = word_length_for(identity)
    return [
        CD_HIT_2D,
        "-i", str(known_faa),
        "-i2", str(cand_faa),
        "-o", str(out_faa),
        "-c", str(identity),
        "-n", str(word_length),
        "-aS", str(coverage),
        "-l", str(min_length),
        "-g", "1",     # accurate mode: match against the most similar known
        "-d", "0",     # keep full names (up to first space) in the .clstr file
    ]


def run_cd_hit_2d(
    known_faa: Path,
    cand_faa: Path,
    out_faa: Path,
    identity: float = IDENTITY_THRESHOLD,
    coverage: float = COVERAGE_SHORTER,
    min_length: int = MIN_LENGTH,
    word_length: int | None = None,
) -> Path:
    """Run cd-hit-2d (known = db1, candidates = db2). Return the .clstr path."""
    cmd = build_cd_hit_cmd(
        known_faa, cand_faa, out_faa, identity, coverage, min_length, word_length
    )
    print("  $ " + " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"cd-hit-2d failed with exit code {result.returncode}")
    return out_faa.with_suffix(out_faa.suffix + ".clstr")


# --------------------------------------------------------------------------- #
# Stage 4 - read CD-HIT output
# --------------------------------------------------------------------------- #
def read_fasta_ids(path: Path) -> set[str]:
    """Return the set of sequence ids (survivors) in a FASTA file."""
    ids = set()
    with path.open() as handle:
        for line in handle:
            if line.startswith(">"):
                ids.add(line[1:].split()[0].strip())
    return ids


def parse_clstr(path: Path) -> dict[str, tuple[str, float]]:
    """
    Map each removed candidate id -> (matched_known_name, pct_identity).

    In a cd-hit-2d cluster the representative line (marked '*') is the known
    beta-AMP; the member lines are candidates removed for matching it.
    """
    import re

    line_re = re.compile(r">(?P<name>.+?)\.\.\.\s+(?P<tail>\*|at\s+.*?([\d.]+)%)")
    removed: dict[str, tuple[str, float]] = {}
    representative = None
    members: list[tuple[str, float]] = []

    def flush():
        if representative is not None:
            for cand_id, pct in members:
                removed[cand_id] = (representative, pct)

    with path.open() as handle:
        for line in handle:
            if line.startswith(">Cluster"):
                flush()
                representative, members = None, []
                continue
            match = line_re.search(line)
            if not match:
                continue
            name = match.group("name").strip()
            if match.group("tail").strip() == "*":
                representative = name          # the known beta-AMP
            else:
                pct = float(match.group(3))
                members.append((name, pct))    # a removed candidate
    flush()
    return removed


# --------------------------------------------------------------------------- #
# Stage 5 - percentage identity of survivors vs all knowns
# --------------------------------------------------------------------------- #
def _make_aligner() -> PairwiseAligner:
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 1
    aligner.mismatch_score = -1
    aligner.open_gap_score = -2
    aligner.extend_gap_score = -1
    return aligner


def align_stats(seq_a: str, seq_b: str, aligner: PairwiseAligner) -> tuple[float, float]:
    """
    Return (identity_pct, coverage_pct) for the optimal global alignment.

      identity = identical aligned residues / length of the shorter sequence
                 (mirrors CD-HIT's 'global sequence identity' definition)
      coverage = aligned residues of the shorter sequence / its length  (CD-HIT -aS)
    """
    alignment = aligner.align(seq_a, seq_b)[0]
    identical = 0
    aligned = 0
    for (a0, a1), (b0, b1) in zip(alignment.aligned[0], alignment.aligned[1]):
        aligned += a1 - a0
        for offset in range(a1 - a0):
            if seq_a[a0 + offset] == seq_b[b0 + offset]:
                identical += 1
    shorter = min(len(seq_a), len(seq_b))
    return round(100.0 * identical / shorter, 2), round(100.0 * aligned / shorter, 2)


def score_candidates(
    candidates: list[dict],
    known: list[dict],
    identity: float = IDENTITY_THRESHOLD,
    coverage: float = COVERAGE_SHORTER,
) -> None:
    """
    Score every candidate against all knowns (in place). Adds to each candidate:
      scores        : {known_name: identity_pct}
      cov_scores    : {known_name: coverage_pct}
      closest_known : name of the highest-identity known
      max_pct       : that identity
      max_cov       : coverage against that same closest known
      cross_hit     : (known_name, identity, coverage) if some known meets BOTH
                      the identity and coverage cutoffs, else None
    """
    aligner = _make_aligner()
    id_cut = identity * 100
    cov_cut = coverage * 100
    for i, cand in enumerate(candidates, 1):
        scores, cov_scores, qualifying = {}, {}, []
        for k in known:
            ident, cov = align_stats(cand["seq"], k["seq"], aligner)
            scores[k["name"]] = ident
            cov_scores[k["name"]] = cov
            if ident >= id_cut and cov >= cov_cut:
                qualifying.append((k["name"], ident, cov))
        closest = max(scores, key=scores.get)
        cand["scores"] = scores
        cand["cov_scores"] = cov_scores
        cand["closest_known"] = closest
        cand["max_pct"] = scores[closest]
        cand["max_cov"] = cov_scores[closest]
        cand["cross_hit"] = max(qualifying, key=lambda t: t[1]) if qualifying else None
        if i % 50 == 0:
            print(f"  scored {i}/{len(candidates)} candidates")


# --------------------------------------------------------------------------- #
# Stage 6 - write result spreadsheets
# --------------------------------------------------------------------------- #
def write_kept_xlsx(kept: list[dict], known: list[dict], path: Path) -> None:
    """Truly-novel candidates as rows; % identity to each known as columns."""
    known_names = [k["name"] for k in known]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "kept"
    sheet.append(
        ["S.N", "ID", "NAME", "SEQUENCE", "closest_known", "max_pct"] + known_names
    )
    for row in kept:
        sheet.append(
            [row["sn"], row["id"], row["name"], row["seq"],
             row["closest_known"], row["max_pct"]]
            + [row["scores"][name] for name in known_names]
        )
    workbook.save(path)


def write_removed_xlsx(
    removed: list[dict], clstr: dict[str, tuple[str, float]], path: Path
) -> None:
    """Removed candidates annotated with why (CD-HIT vs cross-check) and the match."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "removed"
    sheet.append(
        ["S.N", "ID", "NAME", "SEQUENCE", "removed_by",
         "matched_known", "identity_pct", "coverage_pct"]
    )
    for cand in removed:
        if cand["removed_by"] == "CD-HIT":
            known_name, pct = clstr.get(cand["sn"], (cand["closest_known"], cand["max_pct"]))
            cov = ""
        else:  # cross-check
            known_name, pct, cov = cand["cross_hit"]
        sheet.append(
            [cand["sn"], cand["id"], cand["name"], cand["seq"],
             cand["removed_by"], known_name, pct, cov]
        )
    workbook.save(path)


# --------------------------------------------------------------------------- #
# Decision
# --------------------------------------------------------------------------- #
def decide(
    candidates: list[dict], survivor_ids: set[str], cross_check: bool = True
) -> tuple[list[dict], list[dict]]:
    """
    Two-stage decision: CD-HIT first, then the pairwise cross-check.
    Sets cand['removed_by'] and returns (kept, removed).

    Lifted verbatim out of main() so the web UI can call it. With
    cross_check=True (the default, and what the CLI uses) this is the original
    logic unchanged; cross_check=False stops after the CD-HIT stage and
    requires no score_candidates() pass.
    """
    kept, removed = [], []
    for cand in candidates:
        if cand["sn"] not in survivor_ids:
            cand["removed_by"] = "CD-HIT"
            removed.append(cand)
        elif cross_check and cand["cross_hit"] is not None:
            cand["removed_by"] = "cross-check"      # a CD-HIT miss
            removed.append(cand)
        else:
            kept.append(cand)
    return kept, removed


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def main() -> None:
    print("[1/6] Reading Excel files ...")
    known = load_known(KNOWN_XLSX)
    candidates = load_candidates(CANDIDATE_XLSX)
    print(f"      {len(known)} known, {len(candidates)} candidates")

    print("[2/6] Writing FASTA (.faa) files ...")
    known_faa = WORK_DIR / "known.faa"
    cand_faa = WORK_DIR / "candidates.faa"
    write_fasta([(k["name"], k["seq"]) for k in known], known_faa)
    write_fasta([(c["sn"], c["seq"]) for c in candidates], cand_faa)

    print("[3/6] Running CD-HIT-2D ...")
    novel_faa = WORK_DIR / "novel.faa"
    clstr_path = run_cd_hit_2d(known_faa, cand_faa, novel_faa)

    print("[4/6] Reading CD-HIT output ...")
    survivor_ids = read_fasta_ids(novel_faa)
    clstr = parse_clstr(clstr_path)

    print("[5/6] Scoring every candidate vs all knowns ...")
    score_candidates(candidates, known)

    kept, removed = decide(candidates, survivor_ids)
    n_cdhit = sum(1 for c in removed if c["removed_by"] == "CD-HIT")
    n_cross = sum(1 for c in removed if c["removed_by"] == "cross-check")

    print("[6/6] Writing result spreadsheets ...")
    write_kept_xlsx(kept, known, KEPT_XLSX)
    write_removed_xlsx(removed, clstr, REMOVED_XLSX)

    print("\nDone.")
    print(f"  {len(candidates)} candidates")
    print(f"    removed by CD-HIT      : {n_cdhit}")
    print(f"    removed by cross-check : {n_cross}  (near-duplicates CD-HIT missed)")
    print(f"    kept (truly novel)     : {len(kept)}")
    print(f"  kept    : {KEPT_XLSX}")
    print(f"  removed : {REMOVED_XLSX}")
    print(f"  fasta   : {known_faa}, {cand_faa}, {novel_faa}")


if __name__ == "__main__":
    main()
