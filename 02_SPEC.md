# GPX export integrity check

## Selection · 2026-12-03

| Candidate | Pain | Willingness to pay | Competitive gap | MVP feasibility | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pre-print G-code audit | 5 | 4 | 3 | 2 | 14 |
| GPX export integrity | 4 | 3 | 4 | 5 | 16 |
| E-invoice preflight | 5 | 4 | 2 | 2 | 13 |
| Subtitle delivery QA | 4 | 4 | 2 | 4 | 14 |
| Podcast feed preflight | 4 | 4 | 3 | 3 | 14 |

Choose an offline before-and-after GPX metadata check. A user reported named route turns and stops disappearing during an import/export round trip. Existing GPX validators check format and comparison tools emphasize route statistics. Compare corresponding points and report whether export removed metadata, with no location disclosure. Competitive gap and willingness to pay are hypotheses. [User report](https://github.com/gpxstudio/gpx.studio/issues/412) · [GPX CLI](https://gpx.readthedocs.io/en/stable/cli.html) · [GPX comparison tool](https://ilovegpx.org/compare)

G-code safety depends on printer-specific state. E-invoicing has overlapping full validators and profile rules. Subtitle thresholds depend on delivery specifications. Podcast validation is most valuable when it can verify live media and ingestion.

## Core flow

1. Keep the original GPX before re-exporting it from an editor.
2. Run the checker with the original and exported files.
3. Review aggregate findings before sending the export to a navigation device.

## Scope and stack

Python 3.11+ and standard library only. In scope: two local GPX 1.1 files for a geometry-preserving round trip, paired route/track points, and aggregate JSON findings. Use only synthetic test inputs.

Out of scope: route matching after editing or rounding coordinates, standalone waypoints, track-segment comparison, full schema validation, maps, repair, uploading, navigation advice, and judging whether zero elevation is correct.

```text
gpx-export-check/
├── .gitignore
├── README.md
├── 02_SPEC.md
├── gpx_export_check.py
└── tests/
    └── test_gpx_export_check.py
```

README documents the geometry-preserving limitation, the field checks, supported input, output and exit codes, and `python3 -m unittest discover -s tests -v`. Ignore real GPX files. Exclude machine paths and internal handoff notes from the publication tree.

## CLI and data contract

`python3 gpx_export_check.py ORIGINAL.gpx EXPORTED.gpx`

- Accept two local regular files, each at most 8 MiB. Require well-formed UTF-8 XML with root `gpx` in namespace `http://www.topografix.com/GPX/1/1` and unqualified `version="1.1"`. Reject DOCTYPE and never resolve external resources. Follow only direct-child paths `gpx/rte/rtept` and `gpx/trk/trkseg/trkpt`, all in the GPX namespace. Flatten each point type separately in document order. Ignore standalone waypoints and other paths. [GPX 1.1 schema](https://www.topografix.com/GPX/1/1/)
- Compare point counts and ordered coordinate pairs separately for routes and tracks. Every counted point must have finite decimal `lat` and `lon` in inclusive ranges −90 to 90 and −180 to 180, respectively. Compare numerically, so 1.0 and 1.00 are equal. Numeric strings use optional ASCII sign, one or more ASCII digits, and optional period followed by one or more ASCII digits. Strip surrounding XML whitespace. Do not accept exponents. Reject if the two files have no counted points, or either ordered sequence differs.
- For each point, inspect at most one direct GPX child per relevant field. Duplicates or child elements inside a checked field are input errors. Treat absent fields and fields with only whitespace as empty. For both point types check `ele` and `time`. For route points also check `name`, `cmt`, `desc`, and `sym`. A filled original field that is empty in the export increments the corresponding loss count. If original `ele` is empty and exported nonempty `ele` is numeric zero, increment the added-zero count. Require all nonempty inspected elevations to be finite decimals using the coordinate syntax. Other field values are checked for presence only.
- Emit one JSON object with nonnegative integer fields `route_points` and `track_points`, a `lost` object with nonnegative integer fields `ele`, `time`, `name`, `cmt`, `desc`, and `sym`, and a nonnegative integer `added_zero_elevation`. Exit 0 if all counts inside `lost` and `added_zero_elevation` are zero. Exit 1 if any is positive. Both produce a report and empty stderr.
- Exit 2 for CLI, parse, structure, I/O or comparison errors with no report and one fixed diagnostic. Diagnostics must never contain file paths, coordinates, field values, or raw exceptions. Help exits 0. No file writes or network calls.

## Acceptance criteria

1. Compare two synthetic exports with matching coordinates in different decimal representations. Confirm exact route and track counts, no findings and exit 0.
2. On paired route and track points, remove timestamp and elevation from one point each, remove all four checked cues from a route point, and add zero elevation where none existed on another point. Confirm exact loss counts, added-zero count, and exit 1. Original explicit zero retained in export does not count.
3. A mismatched ordered coordinate sequence, a changed point count, and two zero-point files each give exit 2. Mixed routes and tracks are paired by type. Metadata nested in foreign extensions and standalone waypoints has no effect.
4. Malformed XML, a DOCTYPE, a wrong namespace, invalid coordinate or elevation, duplicate checked field, oversized input, and missing arguments each give exit 2, empty stdout, and one fixed diagnostic. Private synthetic markers in paths and contents never appear in either stream.
5. Run the documented suite and a CLI smoke test offline. Verify input hashes and directory entries are unchanged. The tracked tree contains only the five specified files.
