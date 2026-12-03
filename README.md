# gpx-export-check

Re-exporting a GPX file from a route editor can quietly drop the details you added by hand: turn names, stop descriptions, symbols, timestamps and elevations. Some editors also fill in an elevation of `0` where there was none. **gpx-export-check** compares the original file with the export and tells you, in aggregate counts, what went missing, before you load the export onto a navigation device.

It runs offline with Python 3.11+ and the standard library. It reads two local files and doesn't write anything. The report contains counts only, never coordinates or field values.

## Usage

```sh
python3 gpx_export_check.py ORIGINAL.gpx EXPORTED.gpx
```

Keep a copy of the original before you re-export, then run the check on both files. There is nothing to install and there are no environment variables.

### Output

```json
{
  "route_points": 5,
  "track_points": 4,
  "lost": {
    "ele": 2,
    "time": 2,
    "name": 1,
    "cmt": 1,
    "desc": 1,
    "sym": 1
  },
  "added_zero_elevation": 2
}
```

| Field | Meaning |
| --- | --- |
| `route_points`, `track_points` | Points compared (the same in both files) |
| `lost.<field>` | Points where the original had the field filled in and the export has it missing or blank |
| `added_zero_elevation` | Points with no elevation in the original that have an elevation of zero (`0`, `0.0`, `-0`…) in the export |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Nothing lost and no zero elevations added |
| 1 | At least one loss or added zero. The report is printed, with nothing on stderr |
| 2 | Bad arguments, an unreadable or invalid file, or files that can't be paired. stdout is empty and stderr has one fixed message |

Error messages never include file paths, coordinates, field values or raw exception text. `--help` prints usage and exits 0.

## Geometry-preserving round trips only

The check is for an **import → export round trip that keeps the geometry the same**. Points are paired by position in the file, separately for routes and tracks, so the two files must have:

- the same number of route points and the same number of track points, and
- the same ordered latitude/longitude pairs for each type, compared numerically (`47.1` equals `47.100` and `+47.1`).

If you edited the route, or the export rounded or simplified coordinates, the files can't be paired and the tool exits with 2 rather than guessing. Two files with no route or track points also exit with 2.

## What is checked

- **Input:** each file must be a local regular file of at most 8 MiB, containing well-formed UTF-8 XML. The root must be `<gpx version="1.1">` in the `http://www.topografix.com/GPX/1/1` namespace. A `DOCTYPE` is rejected and external resources are never loaded.
- **Points:** only route points at `gpx/rte/rtept` and track points at `gpx/trk/trkseg/trkpt`, all in the GPX namespace, are compared. Track segments are flattened in order. Standalone waypoints (`wpt`) and anything inside `<extensions>` or another namespace are ignored.
- **Coordinates:** every compared point needs `lat` in −90…90 and `lon` in −180…180, inclusive. The number syntax is an optional sign, digits, and optionally a point followed by digits, with surrounding whitespace allowed. Exponents, `NaN` and `inf` are rejected.
- **Fields:** only direct GPX children of a point are checked. For route points that's `ele`, `time`, `name`, `cmt`, `desc` and `sym`. For track points it's `ele` and `time`. A missing field and a whitespace-only field both count as empty. A checked field that appears twice, or contains child elements, is an input error. Any nonempty `ele` must be a valid decimal. The other fields are checked for presence only, so a changed value is not a finding.

## Limitations

- The tool doesn't match routes after edits or coordinate rounding, and doesn't compare waypoints or track-segment boundaries.
- It doesn't fully validate files against the GPX schema.
- It doesn't draw maps, repair files, upload anything or give navigation advice.
- It doesn't judge whether an elevation of zero is correct. It only flags zeros that the export introduced.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

Every test file is synthetic and built at test time. The suite includes CLI smoke tests that run the script as a subprocess. They confirm three things: input hashes and the directory listing are unchanged, no synthetic marker, coordinate or field value appears in stdout or stderr, and the project contains only its five source files. It needs no network access and no extra packages.
