#!/usr/bin/env python3
"""gpx-export-check: did re-exporting a GPX file drop point metadata?

Compares an original GPX 1.1 file with a re-exported copy of the same route
or track. After confirming that the geometry is unchanged, it counts route and
track points whose elevation, time, name, comment, description or symbol was
present in the original but is missing from the export, and points where the
export added a zero elevation that wasn't there before.

Reports aggregate counts only; never prints coordinates or field values.
Offline and read-only. Python 3.11+, standard library only.
"""

import argparse
import json
import os
import re
import stat
import sys
import xml.parsers.expat
from decimal import Decimal

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2

MAX_FILE_BYTES = 8 * 1024 * 1024
GPX_NS = "http://www.topografix.com/GPX/1/1"
NS_SEP = "\x1f"

ROUTE = "route"
TRACK = "track"
ROUTE_PATH = ("gpx", "rte", "rtept")
TRACK_PATH = ("gpx", "trk", "trkseg", "trkpt")
FIELDS = {
    ROUTE: ("ele", "time", "name", "cmt", "desc", "sym"),
    TRACK: ("ele", "time"),
}
LOST_KEYS = ("ele", "time", "name", "cmt", "desc", "sym")

XML_WS = " \t\r\n"
NUMBER_RE = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?\Z")

PROG = "gpx_export_check.py"

# Fixed diagnostics: never include paths, coordinates, values or exception text.
MSG_USAGE = "invalid arguments; usage: python3 gpx_export_check.py ORIGINAL.gpx EXPORTED.gpx"
MSG_UNREADABLE = "cannot read the %s file; it must be a readable regular file"
MSG_TOO_LARGE = "the %s file is larger than 8 MiB"
MSG_NOT_UTF8 = "the %s file is not valid UTF-8"
MSG_DOCTYPE = "the %s file contains a DOCTYPE declaration, which is not allowed"
MSG_MALFORMED = "the %s file is not well-formed XML"
MSG_NOT_GPX = "the %s file is not GPX 1.1 (root gpx in the GPX 1.1 namespace with version=\"1.1\")"
MSG_COORDINATE = "the %s file has a point with a missing or invalid lat or lon"
MSG_ELEVATION = "the %s file has a point with an invalid elevation"
MSG_DUPLICATE = "the %s file has a point with a duplicate checked field"
MSG_NESTED = "the %s file has a checked field that contains child elements"
MSG_NO_POINTS = "neither file has any route or track points to compare"
MSG_COUNT = "the route or track point counts differ, so the files cannot be paired"
MSG_GEOMETRY = "the route or track coordinates differ, so the files cannot be paired"
MSG_INTERNAL = "could not compare the files"


class CheckError(Exception):
    """An input problem, reported with a fixed message only."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class _Stop(Exception):
    """Raised from expat handlers to stop parsing with a message template."""

    def __init__(self, template):
        super().__init__(template)
        self.template = template


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------

def parse_number(text):
    """Return a Decimal for the strict decimal syntax, or None."""
    if text is None:
        return None
    text = text.strip(XML_WS)
    if not NUMBER_RE.match(text):
        return None
    return Decimal(text)


def parse_coordinate(attrs):
    lat = parse_number(attrs.get("lat"))
    lon = parse_number(attrs.get("lon"))
    if lat is None or lon is None:
        raise _Stop(MSG_COORDINATE)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise _Stop(MSG_COORDINATE)
    return lat, lon


# ---------------------------------------------------------------------------
# Files and parsing
# ---------------------------------------------------------------------------

def read_limited(path, which):
    try:
        # O_NONBLOCK keeps a FIFO from blocking the open; no effect on regular files.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except (OSError, ValueError):
        raise CheckError(MSG_UNREADABLE % which)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise CheckError(MSG_UNREADABLE % which)
        with os.fdopen(fd, "rb") as fh:
            fd = None
            data = fh.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise CheckError(MSG_UNREADABLE % which)
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > MAX_FILE_BYTES:
        raise CheckError(MSG_TOO_LARGE % which)
    return data


class _GpxReader:
    """Streams a GPX document, collecting route and track points in order.

    Each point is (lat, lon, fields) where fields maps a checked field name to
    its stripped text ("" when absent or whitespace-only).
    """

    def __init__(self):
        self.stack = []          # (namespace, local) of open elements
        self.points = {ROUTE: [], TRACK: []}
        self.point = None        # (kind, lat, lon, fields, depth) while inside a point
        self.field = None        # (name, depth, [text parts]) while inside a field
        self.root_seen = False

    def start(self, name, attrs):
        if self.field is not None:
            raise _Stop(MSG_NESTED)
        ns, local = name.split(NS_SEP, 1) if NS_SEP in name else (None, name)
        depth = len(self.stack)
        self.stack.append((ns, local))

        if depth == 0:
            if ns != GPX_NS or local != "gpx" or attrs.get("version") != "1.1":
                raise _Stop(MSG_NOT_GPX)
            self.root_seen = True
            return

        if self.point is not None:
            kind, _, _, fields, point_depth = self.point
            if depth == point_depth + 1 and ns == GPX_NS and local in FIELDS[kind]:
                if local in fields:
                    raise _Stop(MSG_DUPLICATE)
                self.field = (local, depth, [])
            return

        path = self._gpx_path()
        if path == ROUTE_PATH:
            kind = ROUTE
        elif path == TRACK_PATH:
            kind = TRACK
        else:
            return
        lat, lon = parse_coordinate(attrs)
        self.point = (kind, lat, lon, {}, depth)

    def _gpx_path(self):
        if any(ns != GPX_NS for ns, _ in self.stack):
            return None
        return tuple(local for _, local in self.stack)

    def chars(self, data):
        if self.field is not None:
            self.field[2].append(data)

    def end(self, _name):
        depth = len(self.stack) - 1
        self.stack.pop()
        if self.field is not None and self.field[1] == depth:
            name, _, parts = self.field
            self.point[3][name] = "".join(parts).strip(XML_WS)
            self.field = None
            return
        if self.point is not None and self.point[4] == depth:
            kind, lat, lon, fields, _ = self.point
            for field_name in FIELDS[kind]:
                fields.setdefault(field_name, "")
            if fields["ele"] and parse_number(fields["ele"]) is None:
                raise _Stop(MSG_ELEVATION)
            self.points[kind].append((lat, lon, fields))
            self.point = None


def read_points(data, which):
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise CheckError(MSG_NOT_UTF8 % which)

    reader = _GpxReader()
    parser = xml.parsers.expat.ParserCreate(encoding="UTF-8", namespace_separator=NS_SEP)
    parser.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def reject_doctype(*_args):
        raise _Stop(MSG_DOCTYPE)

    parser.StartDoctypeDeclHandler = reject_doctype
    parser.EntityDeclHandler = reject_doctype
    parser.ExternalEntityRefHandler = reject_doctype
    parser.StartElementHandler = reader.start
    parser.EndElementHandler = reader.end
    parser.CharacterDataHandler = reader.chars

    try:
        parser.Parse(data, True)
    except _Stop as exc:
        raise CheckError(exc.template % which)
    except (xml.parsers.expat.ExpatError, ValueError, RecursionError):
        raise CheckError(MSG_MALFORMED % which)
    if not reader.root_seen:
        raise CheckError(MSG_MALFORMED % which)
    return reader.points


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

def compare(original, exported):
    for kind in (ROUTE, TRACK):
        if len(original[kind]) != len(exported[kind]):
            raise CheckError(MSG_COUNT)
    if not original[ROUTE] and not original[TRACK]:
        raise CheckError(MSG_NO_POINTS)
    for kind in (ROUTE, TRACK):
        for (lat_a, lon_a, _), (lat_b, lon_b, _) in zip(original[kind], exported[kind]):
            if lat_a != lat_b or lon_a != lon_b:
                raise CheckError(MSG_GEOMETRY)

    lost = {key: 0 for key in LOST_KEYS}
    added_zero = 0
    for kind in (ROUTE, TRACK):
        for (_, _, before), (_, _, after) in zip(original[kind], exported[kind]):
            for field_name in FIELDS[kind]:
                if before[field_name] and not after[field_name]:
                    lost[field_name] += 1
            if not before["ele"] and after["ele"] and parse_number(after["ele"]) == 0:
                added_zero += 1

    return {
        "route_points": len(original[ROUTE]),
        "track_points": len(original[TRACK]),
        "lost": lost,
        "added_zero_elevation": added_zero,
    }


def check(original_path, exported_path):
    original = read_points(read_limited(original_path, "original"), "original")
    exported = read_points(read_limited(exported_path, "exported"), "exported")
    return compare(original, exported)


def exit_code(report):
    findings = sum(report["lost"].values()) + report["added_zero_elevation"]
    return EXIT_FINDINGS if findings else EXIT_OK


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's own messages can echo caller-provided arguments.
        fail(MSG_USAGE)


def fail(message):
    sys.stderr.write("%s: error: %s\n" % (PROG, message))
    sys.exit(EXIT_ERROR)


def build_parser():
    parser = _Parser(
        prog=PROG, allow_abbrev=False,
        description="Compare an original GPX 1.1 file with a re-exported copy and count "
                    "route/track point metadata the export dropped. Offline.",
    )
    parser.add_argument("original", metavar="ORIGINAL.gpx", help="the GPX file before export")
    parser.add_argument("exported", metavar="EXPORTED.gpx", help="the re-exported GPX file")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        report = check(args.original, args.exported)
    except CheckError as exc:
        fail(exc.message)
    except Exception:
        fail(MSG_INTERNAL)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
