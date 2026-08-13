#!/usr/bin/env python3
"""
Local web UI for the beta-AMP novelty filter.

All filtering, alignment and cluster parsing is imported from
filter_candidates.py -- nothing is reimplemented here. This module only does
I/O: parsing uploads, marshalling to/from the browser, and writing workbooks.

Run with:  python app.py
"""

from __future__ import annotations

import datetime as _dt
import io
import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd
from flask import Flask, jsonify, render_template, request, send_file
from openpyxl import Workbook

import filter_candidates as fc
from filter_candidates import (
    STANDARD_AA,
    _clean_sequence,
    _find_column,
    _read_rows,
    build_cd_hit_cmd,
    decide,
    parse_clstr,
    read_fasta_ids,
    run_cd_hit_2d,
    score_candidates,
    word_length_for,
    write_fasta,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024

ALLOWED_EXT = {".xls", ".xlsx", ".csv", ".fasta", ".fa"}

# Autodetect keyword order. The first group mirrors what the CLI's load_known /
# load_candidates look for, so an unmodified spreadsheet picks the same columns
# the CLI would have picked.
ID_KEYWORDS = {
    "known": (("name", "family"), ("s.n", "sn", "id")),
    "candidate": (("s.n", "s.n.", "sn"), ("id", "name")),
}


# --------------------------------------------------------------------------- #
# Upload parsing -> a uniform {columns, rows} grid
# --------------------------------------------------------------------------- #
def _scalar(value):
    """Normalise a cell to something JSON-safe that str()s the way the CLI would."""
    if value is None:
        return None
    if isinstance(value, (int, float, str, bool)):
        return value
    return str(value)


def _grid_from_fasta(data: bytes) -> tuple[list[str], list[list]]:
    """
    Split each header into (id, description) at the first run of whitespace.

    This mirrors what cd-hit-2d itself does -- it truncates FASTA headers at the
    first space -- so the id we key on here is byte-identical to the one CD-HIT
    will report back in its .clstr file. The remainder of the header is kept as
    a human-readable name rather than being discarded, so a conventional
    ">AMP001 Magainin-2 Xenopus laevis" header stays fully usable.
    """
    rows, header, chunks = [], None, []

    def flush():
        if header is not None:
            ident, _, description = header.partition(" ")
            rows.append([ident, description.strip(), "".join(chunks)])

    for raw in data.decode("utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(">"):
            flush()
            # Tabs count as header separators too, so fold them to spaces first.
            header, chunks[:] = line[1:].replace("\t", " ").strip(), []
        elif header is not None:
            chunks.append(line)
    flush()
    return ["id", "name", "sequence"], rows


def _grid_from_dataframe(frame: pd.DataFrame) -> tuple[list[str], list[list]]:
    frame = frame.where(pd.notna(frame), None)
    columns = [str(c) for c in frame.columns]
    rows = [[_scalar(v) for v in rec] for rec in frame.itertuples(index=False, name=None)]
    return columns, [r for r in rows if any(v is not None and str(v).strip() for v in r)]


def parse_upload(filename: str, data: bytes) -> tuple[list[str], list[list]]:
    """Return (column_names, rows) for any supported upload format."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"Unsupported file type '{ext}'. Use: {', '.join(sorted(ALLOWED_EXT))}")

    if ext in (".fasta", ".fa"):
        return _grid_from_fasta(data)

    if ext == ".xlsx":
        # Same code path the CLI uses, so .xlsx inputs parse byte-identically.
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
            handle.write(data)
            temp = Path(handle.name)
        try:
            header, body = _read_rows(temp)
        finally:
            temp.unlink(missing_ok=True)
        columns = [str(c) if c is not None else f"column_{i+1}" for i, c in enumerate(header)]
        return columns, [[_scalar(v) for v in row] for row in body]

    if ext == ".xls":
        return _grid_from_dataframe(pd.read_excel(io.BytesIO(data), engine="xlrd"))

    return _grid_from_dataframe(pd.read_csv(io.BytesIO(data)))


def autodetect(
    columns: list[str], role: str, is_fasta: bool = False
) -> tuple[int | None, int | None, int | None]:
    """
    Return (id_col, name_col, seq_col) indexes; None where detection failed.

    name_col is the optional human-readable label shown alongside results. It is
    never used for matching -- matching is always on id_col, because that is what
    cd-hit-2d keys on.
    """
    if is_fasta:
        # We built these three columns ourselves in _grid_from_fasta, so there is
        # nothing to guess. Skipping the keyword search also avoids the 'known'
        # role's ("name", "family") rule latching onto the description column.
        return 0, 1, 2

    header = tuple(columns)
    id_idx = None
    for keywords in ID_KEYWORDS[role]:
        try:
            id_idx = _find_column(header, *keywords)
            break
        except ValueError:
            continue
    try:
        seq_idx = _find_column(header, "seq")
    except ValueError:
        seq_idx = None

    # A "name"/"description" column is only worth offering as a label when it is
    # not already serving as the ID or the sequence.
    name_idx = None
    for keyword in ("name", "description", "annotation", "label"):
        try:
            candidate = _find_column(header, keyword)
        except ValueError:
            continue
        if candidate not in (id_idx, seq_idx):
            name_idx = candidate
            break

    return id_idx, name_idx, seq_idx


# --------------------------------------------------------------------------- #
# Validation surfaced in the UI before the run
# --------------------------------------------------------------------------- #
def validate(rows: list[list], id_col: int, seq_col: int, role: str) -> dict:
    warnings, ids, blank, nonstandard = [], [], 0, {}

    for row in rows:
        ident = "" if row[id_col] is None else str(row[id_col]).strip()
        seq = _clean_sequence(row[seq_col]) if row[seq_col] is not None else ""
        if not ident or not seq:
            blank += 1
            continue
        ids.append(ident)
        unknown = set(seq) - STANDARD_AA
        if unknown:
            nonstandard[ident] = "".join(sorted(unknown))

    seen, dupes = set(), []
    for ident in ids:
        if ident in seen and ident not in dupes:
            dupes.append(ident)
        seen.add(ident)

    whitespace = sorted({i for i in ids if any(c.isspace() for c in i)})

    if dupes:
        warnings.append({
            "level": "error",
            "text": f"{len(dupes)} duplicate ID(s) in the {role} file: "
                    f"{', '.join(dupes[:8])}{' ...' if len(dupes) > 8 else ''}. "
                    "CD-HIT keys sequences by ID, so duplicates collide and the join "
                    "back to the spreadsheet will attach results to the wrong row.",
        })
    if whitespace:
        warnings.append({
            "level": "error",
            "text": f"{len(whitespace)} {role} ID(s) contain whitespace: "
                    f"{', '.join(repr(i) for i in whitespace[:5])}"
                    f"{' ...' if len(whitespace) > 5 else ''}. "
                    "cd-hit-2d truncates FASTA headers at the first space, so these "
                    "will not join back correctly.",
        })
    if blank:
        warnings.append({
            "level": "warn",
            "text": f"{blank} {role} row(s) skipped for a blank ID or blank sequence.",
        })
    if nonstandard:
        items = list(nonstandard.items())[:5]
        warnings.append({
            "level": "warn",
            "text": f"{len(nonstandard)} {role} sequence(s) contain non-standard residues: "
                    + "; ".join(f"{k} ({v})" for k, v in items)
                    + (" ..." if len(nonstandard) > 5 else ""),
        })

    return {"warnings": warnings, "usable": len(ids), "blocking": any(
        w["level"] == "error" for w in warnings)}


def _optional_col(value) -> int | None:
    """Coerce a name-column index that the UI may send as null/'' to int|None."""
    if value is None or value == "":
        return None
    return int(value)


def build_records(
    rows: list[list], id_col: int, seq_col: int, role: str, name_col: int | None = None
) -> list[dict]:
    """
    Rows -> the dict shape filter_candidates expects.

    'label' is the optional display name. It is deliberately a separate key from
    'name': filter_candidates keys its score tables off 'name', so that has to
    stay equal to the ID that cd-hit-2d sees.
    """
    records = []
    for row in rows:
        ident = "" if row[id_col] is None else str(row[id_col]).strip()
        if row[seq_col] is None:
            continue
        seq = _clean_sequence(row[seq_col])
        if not ident or not seq:
            continue
        label = ""
        if name_col is not None and name_col < len(row) and row[name_col] is not None:
            label = str(row[name_col]).strip()
        if role == "known":
            records.append({"name": ident, "label": label, "seq": seq})
        else:
            records.append(
                {"sn": ident, "id": ident, "name": ident, "label": label, "seq": seq})
    return records


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.get("/")
def index():
    return render_template(
        "index.html",
        defaults={
            "identity": int(fc.IDENTITY_THRESHOLD * 100),
            "coverage": int(fc.COVERAGE_SHORTER * 100),
            "min_length": fc.MIN_LENGTH,
        },
    )


@app.post("/api/upload")
def api_upload():
    role = request.form.get("role", "candidate")
    if role not in ("known", "candidate"):
        return jsonify(ok=False, error="role must be 'known' or 'candidate'"), 400
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify(ok=False, error="No file received."), 400

    try:
        columns, rows = parse_upload(upload.filename, upload.read())
    except Exception as exc:
        return jsonify(ok=False, error=f"Could not read {upload.filename}: {exc}"), 400

    if not rows:
        return jsonify(ok=False, error=f"{upload.filename} contains no data rows."), 400

    is_fasta = Path(upload.filename).suffix.lower() in (".fasta", ".fa")
    id_idx, name_idx, seq_idx = autodetect(columns, role, is_fasta)
    return jsonify(
        ok=True,
        filename=upload.filename,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        id_col=id_idx,
        name_col=name_idx,
        seq_col=seq_idx,
        # The UI must prompt rather than guess when this is true.
        seq_col_undetected=seq_idx is None,
        id_col_undetected=id_idx is None,
    )


@app.post("/api/validate")
def api_validate():
    body = request.get_json(silent=True) or {}
    try:
        result = validate(
            body["rows"], int(body["id_col"]), int(body["seq_col"]), body.get("role", "file")
        )
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return jsonify(ok=False, error=f"Invalid validation request: {exc}"), 400
    return jsonify(ok=True, **result)


@app.post("/api/run")
def api_run():
    body = request.get_json(silent=True) or {}
    try:
        identity = float(body["identity"]) / 100.0
        coverage = float(body["coverage"]) / 100.0
        cross_check = bool(body.get("cross_check", False))
        known = build_records(
            body["known"]["rows"], int(body["known"]["id_col"]),
            int(body["known"]["seq_col"]), "known",
            _optional_col(body["known"].get("name_col")))
        candidates = build_records(
            body["candidates"]["rows"], int(body["candidates"]["id_col"]),
            int(body["candidates"]["seq_col"]), "candidate",
            _optional_col(body["candidates"].get("name_col")))
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return jsonify(ok=False, error=f"Invalid run request: {exc}"), 400

    if not known or not candidates:
        return jsonify(ok=False, error="One of the files produced no usable sequences."), 400
    if not 0 < identity <= 1 or not 0 < coverage <= 1:
        return jsonify(ok=False, error="Cutoffs must be between 1 and 100."), 400
    try:
        word_length = word_length_for(identity)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400

    workdir = Path(tempfile.mkdtemp(prefix="ampfilter-"))
    try:
        known_faa = workdir / "known.faa"
        cand_faa = workdir / "candidates.faa"
        novel_faa = workdir / "novel.faa"

        write_fasta([(k["name"], k["seq"]) for k in known], known_faa)
        write_fasta([(c["sn"], c["seq"]) for c in candidates], cand_faa)

        cmd = build_cd_hit_cmd(
            known_faa, cand_faa, novel_faa, identity, coverage, fc.MIN_LENGTH, word_length)
        try:
            clstr_path = run_cd_hit_2d(
                known_faa, cand_faa, novel_faa, identity, coverage,
                fc.MIN_LENGTH, word_length)
        except RuntimeError as exc:
            return jsonify(ok=False, error=str(exc)), 500

        survivor_ids = read_fasta_ids(novel_faa)
        clstr = parse_clstr(clstr_path)

        if cross_check:
            score_candidates(candidates, known, identity, coverage)
        kept, removed = decide(candidates, survivor_ids, cross_check)

        if len(kept) + len(removed) != len(candidates):
            return jsonify(
                ok=False,
                error=(f"Internal accounting error: kept ({len(kept)}) + removed "
                       f"({len(removed)}) = {len(kept) + len(removed)}, but there are "
                       f"{len(candidates)} candidates. Results suppressed."),
            ), 500

        # closest_known carries the known's ID (that is what CD-HIT reports);
        # this maps it back to the readable name so both can be shown.
        known_labels = {k["name"]: k["label"] for k in known if k["label"]}

        rows, unresolved = [], []
        for cand in candidates:
            base = {
                "candidate_id": cand["sn"],
                "candidate_name": cand["label"] or None,
                "sequence": cand["seq"],
                "length": len(cand["seq"]),
            }
            removed_by = cand.get("removed_by")
            if removed_by == "CD-HIT":
                if cand["sn"] in clstr:
                    match, pct = clstr[cand["sn"]]
                else:
                    # Never substitute a fallback percentage -- surface it instead.
                    match, pct = None, None
                    unresolved.append(cand["sn"])
                rows.append({**base, "decision": "REMOVE", "closest_known": match,
                             "identity_pct": pct, "coverage_pct": None,
                             "source": "cdhit",
                             "unresolved": cand["sn"] not in clstr})
            elif removed_by == "cross-check":
                match, pct, cov = cand["cross_hit"]
                rows.append({**base, "decision": "REMOVE", "closest_known": match,
                             "identity_pct": pct, "coverage_pct": cov,
                             "source": "crosscheck", "unresolved": False})
            elif cross_check:
                rows.append({**base, "decision": "KEEP",
                             "closest_known": cand["closest_known"],
                             "identity_pct": cand["max_pct"],
                             "coverage_pct": cand["max_cov"],
                             "source": "crosscheck", "unresolved": False})
            else:
                rows.append({**base, "decision": "KEEP", "closest_known": None,
                             "identity_pct": None, "coverage_pct": None,
                             "source": "cdhit", "unresolved": False})

        # Done in one pass afterwards so every branch above gets the lookup,
        # including the ones that leave closest_known as None.
        for row in rows:
            row["closest_known_name"] = known_labels.get(row["closest_known"]) or None

        warnings = []
        if unresolved:
            warnings.append({
                "level": "error",
                "text": (f"{len(unresolved)} candidate(s) were removed by CD-HIT but have "
                         f"no entry in the cluster map: {', '.join(unresolved[:10])}"
                         f"{' ...' if len(unresolved) > 10 else ''}. Their identity is "
                         "reported as unresolved rather than being back-filled from "
                         "another source."),
            })

        run_params = {
            "timestamp": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "known_file": body.get("known", {}).get("filename", ""),
            "candidate_file": body.get("candidates", {}).get("filename", ""),
            "identity_cutoff_pct": round(identity * 100, 4),
            "coverage_cutoff_pct": round(coverage * 100, 4),
            "word_length": word_length,
            "min_length": fc.MIN_LENGTH,
            "cross_check": cross_check,
            "cd_hit_command": " ".join(cmd),
            "known_count": len(known),
            "candidate_count": len(candidates),
            "removed_count": len(removed),
            "kept_count": len(kept),
            "removed_by_cdhit": sum(1 for c in removed if c["removed_by"] == "CD-HIT"),
            "removed_by_crosscheck": sum(
                1 for c in removed if c["removed_by"] == "cross-check"),
            "unresolved_cluster_ids": len(unresolved),
        }

        return jsonify(
            ok=True,
            summary={
                "known_count": len(known),
                "candidate_count": len(candidates),
                "removed_count": len(removed),
                "kept_count": len(kept),
            },
            rows=rows,
            warnings=warnings,
            run_params=run_params,
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


COLUMNS = ["candidate_id", "candidate_name", "sequence", "decision",
           "closest_known", "closest_known_name",
           "identity_pct", "coverage_pct", "source"]

# Name columns are dropped from the export when the run had no names to show,
# so a run from plain ID-only files exports exactly the sheet it did before.
NAME_COLUMNS = ("candidate_name", "closest_known_name")


def _append_rows(sheet, rows: list[dict], include_crosscheck: bool) -> None:
    present = {c for c in NAME_COLUMNS if any(row.get(c) for row in rows)}
    columns = [c for c in COLUMNS
               if (include_crosscheck or c != "coverage_pct")
               and (c not in NAME_COLUMNS or c in present)]
    sheet.append(columns + ["note"])
    for row in rows:
        note = "no cluster-map entry: identity unresolved" if row.get("unresolved") else ""
        values = []
        for col in columns:
            value = row.get(col)
            if col == "coverage_pct" and value is None:
                value = "n/a (-aS enforced by cd-hit-2d, not reported in .clstr)"
            values.append("" if value is None else value)
        sheet.append(values + [note])


SHEET_FOR_DECISION = {"ALL": "all_candidates", "KEEP": "keep", "REMOVE": "remove"}


@app.post("/api/download")
def api_download():
    """
    Export exactly what the table is currently showing: the rows the client
    sends are already narrowed by the active KEEP/REMOVE tab and the search box,
    and the columns follow the same rule as the table (coverage_pct is only
    present when the cross-check ran).
    """
    body = request.get_json(silent=True) or {}
    rows = body.get("rows")
    params = dict(body.get("run_params") or {})
    view = body.get("view") or {}
    if not isinstance(rows, list) or not rows:
        return jsonify(ok=False, error="Nothing to download — no rows are visible."), 400

    decision = str(view.get("decision", "ALL")).upper()
    if decision not in SHEET_FOR_DECISION:
        decision = "ALL"
    query = str(view.get("query", "") or "")
    include_crosscheck = bool(params.get("cross_check"))

    params["exported_at"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    params["export_filter_tab"] = decision
    params["export_search_query"] = query or "(none)"
    params["rows_exported"] = len(rows)
    params["rows_in_full_run"] = view.get("total", "")
    params["export_keep_count"] = sum(1 for r in rows if r["decision"] == "KEEP")
    params["export_remove_count"] = sum(1 for r in rows if r["decision"] == "REMOVE")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = SHEET_FOR_DECISION[decision]
    _append_rows(sheet, rows, include_crosscheck)

    meta = workbook.create_sheet("run_params")
    meta.append(["parameter", "value"])
    for key, value in params.items():
        meta.append([key, "" if value is None else (
            str(value) if isinstance(value, bool) else value)])

    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"amp-filter-{SHEET_FOR_DECISION[decision]}-{stamp}.xlsx"
    return send_file(
        stream, as_attachment=True, download_name=name,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --------------------------------------------------------------------------- #
# Startup
# --------------------------------------------------------------------------- #
def check_cd_hit() -> str:
    path = shutil.which(fc.CD_HIT_2D)
    if path is None:
        sys.exit(
            f"\nERROR: '{fc.CD_HIT_2D}' was not found on PATH.\n"
            "This app runs cd-hit-2d for every filter run, so it refuses to start\n"
            "without it rather than failing halfway through a request.\n"
            "Install it (e.g. 'apt install cd-hit') or add it to PATH, then retry.\n"
        )
    return path


if __name__ == "__main__":
    binary = check_cd_hit()
    print(f"cd-hit-2d found at: {binary}")
    print("Beta-AMP filter UI running at:  http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
