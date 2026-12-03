"""Unit tests and CLI smoke tests for gpx_export_check.py.

Every GPX file here is synthetic and built at test time.
Run from the project root:  python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "gpx_export_check.py")
sys.path.insert(0, ROOT)

import gpx_export_check as gec  # noqa: E402

MARKER = "SYNTHETIC-MARKER-91f0"
GPX_NS = "http://www.topografix.com/GPX/1/1"
# Coordinates are synthetic; the marker-like digits 47.123456 let the tests
# prove that no coordinate ever appears in output.
LAT, LON = "47.123456", "-122.654321"


def fields_xml(fields):
    return "".join("<%s>%s</%s>" % (k, v, k) for k, v in fields)


def pt(tag, lat, lon, fields=()):
    return '<%s lat="%s" lon="%s">%s</%s>' % (tag, lat, lon, fields_xml(fields), tag)


def gpx(routes=(), tracks=(), extra="", version="1.1", ns=GPX_NS):
    """routes: list of lists of rtept xml; tracks: list of segment lists of trkpt xml."""
    body = '<metadata><name>%s</name></metadata>' % MARKER
    body += '<wpt lat="1" lon="1"><ele>5</ele><name>%s</name></wpt>' % MARKER
    for points in routes:
        body += "<rte><name>%s route</name>%s</rte>" % (MARKER, "".join(points))
    for segments in tracks:
        body += "<trk><name>%s</name>%s</trk>" % (
            MARKER, "".join("<trkseg>%s</trkseg>" % "".join(s) for s in segments))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<gpx xmlns="%s" version="%s" creator="%s">%s%s</gpx>\n'
            % (ns, version, MARKER, body, extra)).encode("utf-8")


FULL_RTE = [("ele", "12.5"), ("time", "2024-01-01T00:00:00Z"), ("name", "%s turn" % MARKER),
            ("cmt", "%s cmt" % MARKER), ("desc", "%s desc" % MARKER), ("sym", "Flag")]
FULL_TRK = [("ele", "100"), ("time", "2024-01-01T00:00:01Z")]


def route_points(n, fields=FULL_RTE, fmt=str):
    return [pt("rtept", fmt(10 + i), fmt(20 + i), fields) for i in range(n)]


def track_points(n, fields=FULL_TRK, fmt=str):
    return [pt("trkpt", fmt(30 + i), fmt(-40 - i), fields) for i in range(n)]


class Workspace(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="%s-" % MARKER)
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def pair(self, original, exported):
        return (self.write("%s-original.gpx" % MARKER, original),
                self.write("%s-exported.gpx" % MARKER, exported))

    def run_cli(self, *args):
        proc = subprocess.run(
            [sys.executable, SCRIPT] + list(args), capture_output=True, cwd=self.dir,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def report(self, original, exported, code=0):
        rc, out, err = self.run_cli(*self.pair(original, exported))
        self.assertEqual(rc, code, err)
        self.assertEqual(err, "")
        for secret in (MARKER, LAT, LON, "12.5", "2024-01-01"):
            self.assertNotIn(secret, out)
        result = json.loads(out)
        self.assertEqual(list(result), ["route_points", "track_points", "lost",
                                        "added_zero_elevation"])
        self.assertEqual(list(result["lost"]), ["ele", "time", "name", "cmt", "desc", "sym"])
        return result

    def assert_error(self, args, message):
        rc, out, err = self.run_cli(*args)
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertEqual(err, "gpx_export_check.py: error: %s\n" % message)
        self.assertNotIn("Traceback", err)
        for secret in (MARKER, LAT, LON):
            self.assertNotIn(secret, err)

    def assert_pair_error(self, original, exported, message):
        self.assert_error(list(self.pair(original, exported)), message)

    def listing(self):
        return sorted(os.listdir(self.dir))


ZERO_LOST = {"ele": 0, "time": 0, "name": 0, "cmt": 0, "desc": 0, "sym": 0}


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# --- Acceptance criterion 1 -------------------------------------------------

class TestCleanRoundTrip(Workspace):
    def test_different_decimal_representations(self):
        original = gpx([route_points(3) + [pt("rtept", LAT, LON, FULL_RTE)]],
                       [[track_points(2), track_points(1)]])
        exported = gpx([route_points(3, fmt=lambda v: "%.6f" % v)
                        + [pt("rtept", " +47.1234560 ", "-122.65432100", FULL_RTE)]],
                       [[track_points(2, fmt=lambda v: "%s.00" % v)],
                        [track_points(1, fmt=lambda v: "%+.1f" % v)]])
        result = self.report(original, exported)
        self.assertEqual(result, {"route_points": 4, "track_points": 3, "lost": ZERO_LOST,
                                  "added_zero_elevation": 0})

    def test_field_values_may_change_without_finding(self):
        changed = [("ele", "12.50"), ("time", "x"), ("name", "other"), ("cmt", "c"),
                   ("desc", "d"), ("sym", "s")]
        result = self.report(gpx([route_points(2)]), gpx([route_points(2, changed)]))
        self.assertEqual(result["lost"], ZERO_LOST)

    def test_negative_zero_equals_zero(self):
        result = self.report(gpx([[pt("rtept", "0", "0")]]),
                             gpx([[pt("rtept", "-0.0", "+0")]]))
        self.assertEqual(result["route_points"], 1)


# --- Acceptance criterion 2 -------------------------------------------------

class TestLosses(Workspace):
    def test_exact_counts(self):
        original = gpx(
            [[pt("rtept", 1, 1, FULL_RTE),      # loses time
              pt("rtept", 2, 2, FULL_RTE),      # loses ele
              pt("rtept", 3, 3, FULL_RTE),      # loses name, cmt, desc, sym
              pt("rtept", 4, 4, [("name", "x")]),  # gains zero ele
              pt("rtept", 5, 5, [("ele", "0")])]],  # explicit zero kept
            [[[pt("trkpt", 6, 6, FULL_TRK),     # loses time
               pt("trkpt", 7, 7, FULL_TRK),     # loses ele
               pt("trkpt", 8, 8, [("time", "t")]),  # gains zero ele
               pt("trkpt", 9, 9, [("ele", "0.0")])]]])  # explicit zero kept
        exported = gpx(
            [[pt("rtept", 1, 1, [f for f in FULL_RTE if f[0] != "time"]),
              pt("rtept", 2, 2, [f for f in FULL_RTE if f[0] != "ele"]),
              pt("rtept", 3, 3, [("ele", "12.5"), ("time", "t"), ("name", "  "),
                                 ("cmt", "\n\t")]),
              pt("rtept", 4, 4, [("name", "x"), ("ele", "0")]),
              pt("rtept", 5, 5, [("ele", "0.000")])]],
            [[[pt("trkpt", 6, 6, [("ele", "100")]),
               pt("trkpt", 7, 7, [("time", "t")]),
               pt("trkpt", 8, 8, [("time", "t"), ("ele", "-0.00")]),
               pt("trkpt", 9, 9, [("ele", "0")])]]])
        result = self.report(original, exported, code=1)
        self.assertEqual(result, {
            "route_points": 5, "track_points": 4,
            "lost": {"ele": 2, "time": 2, "name": 1, "cmt": 1, "desc": 1, "sym": 1},
            "added_zero_elevation": 2,
        })

    def test_nonzero_added_elevation_is_not_a_finding(self):
        result = self.report(gpx([[pt("rtept", 1, 1)]]),
                             gpx([[pt("rtept", 1, 1, [("ele", "3")])]]))
        self.assertEqual(result["added_zero_elevation"], 0)

    def test_whitespace_only_original_is_empty(self):
        result = self.report(gpx([[pt("rtept", 1, 1, [("name", " "), ("ele", "\n")])]]),
                             gpx([[pt("rtept", 1, 1, [("ele", "0")])]]), code=1)
        self.assertEqual(result["lost"], ZERO_LOST)
        self.assertEqual(result["added_zero_elevation"], 1)

    def test_track_points_do_not_check_route_fields(self):
        original = gpx(tracks=[[[pt("trkpt", 1, 1, [("name", "n"), ("sym", "s"),
                                                     ("name", "duplicate ok")])]]])
        result = self.report(original, gpx(tracks=[[[pt("trkpt", 1, 1)]]]))
        self.assertEqual(result["lost"], ZERO_LOST)

    def test_cdata_and_entities_count_as_content(self):
        original = gpx([[pt("rtept", 1, 1, [("name", "<![CDATA[x]]>"), ("cmt", "&amp;")])]])
        exported = gpx([[pt("rtept", 1, 1, [("name", "<!-- only a comment -->")])]])
        result = self.report(original, exported, code=1)
        self.assertEqual((result["lost"]["name"], result["lost"]["cmt"]), (1, 1))


# --- Acceptance criterion 3 -------------------------------------------------

class TestPairing(Workspace):
    def test_coordinate_sequence_mismatch(self):
        swapped = route_points(3)
        swapped[0], swapped[1] = swapped[1], swapped[0]
        self.assert_pair_error(gpx([route_points(3)]), gpx([swapped]), gec.MSG_GEOMETRY)
        moved = gpx(tracks=[[track_points(1, fmt=lambda v: "%s.000001" % v)]])
        self.assert_pair_error(gpx(tracks=[[track_points(1)]]), moved, gec.MSG_GEOMETRY)

    def test_point_count_changed(self):
        self.assert_pair_error(gpx([route_points(3)]), gpx([route_points(2)]), gec.MSG_COUNT)
        self.assert_pair_error(gpx(tracks=[[track_points(2)]]),
                               gpx(tracks=[[track_points(3)]]), gec.MSG_COUNT)

    def test_two_zero_point_files(self):
        self.assert_pair_error(gpx(), gpx(), gec.MSG_NO_POINTS)

    def test_mixed_types_paired_by_type(self):
        # Interleaved and regrouped differently, but each type's order is the same.
        r = route_points(4)
        t = track_points(4)
        original = gpx([r[:2], r[2:]], [[t[:1], t[1:3]], [t[3:]]])
        exported = gpx([r], [[t]])
        result = self.report(original, exported)
        self.assertEqual((result["route_points"], result["track_points"]), (4, 4))
        # A route point turned into a track point breaks pairing.
        self.assert_pair_error(gpx([r[:1]], [[t]]), gpx([], [[t + [pt("trkpt", 10, 20)]]]),
                               gec.MSG_COUNT)

    def test_extensions_and_waypoints_ignored(self):
        ext_pt = ('<rtept lat="1" lon="1"><extensions><x:name xmlns:x="urn:example">%s</x:name>'
                  '<ele>99</ele><name>nested gpx name</name><time>t</time></extensions></rtept>'
                  % MARKER)
        foreign_rte = ('<extensions><rte><rtept lat="5" lon="5"><name>n</name></rtept></rte>'
                       '</extensions>')
        original = gpx([[ext_pt]], extra=foreign_rte)
        exported = gpx([[pt("rtept", 1, 1)]])
        result = self.report(original, exported)
        self.assertEqual(result, {"route_points": 1, "track_points": 0, "lost": ZERO_LOST,
                                  "added_zero_elevation": 0})
        foreign_child = ('<rtept lat="1" lon="1"><y:ele xmlns:y="urn:example">7</y:ele>'
                         '<y:name xmlns:y="urn:example">a</y:name></rtept>')
        result = self.report(gpx([[foreign_child]]), gpx([[pt("rtept", 1, 1)]]))
        self.assertEqual(result["lost"], ZERO_LOST)

    def test_waypoints_only_count_as_no_points(self):
        self.assert_pair_error(gpx(extra='<wpt lat="2" lon="2"/>'), gpx(), gec.MSG_NO_POINTS)


# --- Acceptance criterion 4 -------------------------------------------------

class TestErrors(Workspace):
    GOOD = gpx([route_points(1)])

    def test_malformed(self):
        for data in (b"", b"<gpx", b"not xml", self.GOOD.replace(b"</gpx>", b""),
                     self.GOOD + b"<gpx/>", self.GOOD.replace(b"<metadata>", b"<metadata>&x;")):
            with self.subTest(data=data[:20]):
                self.assert_pair_error(data, self.GOOD, gec.MSG_MALFORMED % "original")
                self.assert_pair_error(self.GOOD, data, gec.MSG_MALFORMED % "exported")

    def test_doctype(self):
        for data in (b'<!DOCTYPE gpx><gpx xmlns="%s" version="1.1"/>' % GPX_NS.encode(),
                     b'<!DOCTYPE gpx [<!ENTITY a "%s">]><gpx xmlns="%s" version="1.1">&a;</gpx>'
                     % (MARKER.encode(), GPX_NS.encode()),
                     b'<!DOCTYPE gpx [<!ENTITY x SYSTEM "file:///etc/hosts">]>'
                     b'<gpx xmlns="%s" version="1.1">&x;</gpx>' % GPX_NS.encode()):
            with self.subTest(data=data[:30]):
                self.assert_pair_error(data, self.GOOD, gec.MSG_DOCTYPE % "original")

    def test_wrong_namespace_or_version(self):
        for data in (gpx([route_points(1)], ns="http://www.topografix.com/GPX/1/0"),
                     gpx([route_points(1)], ns=None or ""),
                     gpx([route_points(1)], version="1.0"),
                     gpx([route_points(1)], version=" 1.1"),
                     b'<gpx version="1.1"/>',
                     b'<g:gpx xmlns:g="%s" g:version="1.1"/>' % GPX_NS.encode(),
                     b'<other xmlns="%s" version="1.1"/>' % GPX_NS.encode()):
            with self.subTest(data=data[60:110]):
                self.assert_pair_error(self.GOOD, data, gec.MSG_NOT_GPX % "exported")

    def test_invalid_coordinates(self):
        for lat, lon in (("90.0000001", "0"), ("-90.1", "0"), ("0", "180.000001"),
                         ("0", "-181"), ("1e1", "0"), ("NaN", "0"), ("inf", "0"),
                         ("1.", "0"), (".5", "0"), ("", "0"), ("١", "0"),
                         ("0x1", "0"), ("1_0", "0"), ("--1", "0"), ("1 2", "0")):
            with self.subTest(lat=lat, lon=lon):
                bad = gpx([[pt("rtept", lat, lon)]])
                self.assert_pair_error(bad, self.GOOD, gec.MSG_COORDINATE % "original")
        missing = gpx(tracks=[[['<trkpt lat="1"/>']]])
        self.assert_pair_error(self.GOOD, missing, gec.MSG_COORDINATE % "exported")
        # Range limits are inclusive.
        edge = gpx([[pt("rtept", "90", "-180"), pt("rtept", "-90.000", "180.0")]])
        self.assertEqual(self.report(edge, edge)["route_points"], 2)

    def test_invalid_elevation(self):
        for ele in ("1e3", "NaN", "abc", "1,5", "1.", "∞"):
            with self.subTest(ele=ele):
                bad = gpx([[pt("rtept", 10, 20, [("ele", ele)])]])
                self.assert_pair_error(self.GOOD, bad, gec.MSG_ELEVATION % "exported")
                bad_trk = gpx(tracks=[[[pt("trkpt", 1, 1, [("ele", ele)])]]])
                self.assert_pair_error(bad_trk, bad_trk, gec.MSG_ELEVATION % "original")

    def test_duplicate_checked_field(self):
        for field in ("ele", "time", "name", "cmt", "desc", "sym"):
            with self.subTest(field=field):
                bad = gpx([[pt("rtept", 10, 20, [(field, "1"), (field, "1")])]])
                self.assert_pair_error(bad, self.GOOD, gec.MSG_DUPLICATE % "original")
        bad = gpx(tracks=[[[pt("trkpt", 1, 1, [("time", "a"), ("time", "b")])]]])
        self.assert_pair_error(bad, bad, gec.MSG_DUPLICATE % "original")

    def test_child_element_in_checked_field(self):
        bad = gpx([[pt("rtept", 10, 20, [("name", "<b>%s</b>" % MARKER)])]])
        self.assert_pair_error(self.GOOD, bad, gec.MSG_NESTED % "exported")

    def test_oversized_input(self):
        big = self.GOOD.replace(b"</gpx>", b"<!--" + b"x" * gec.MAX_FILE_BYTES + b"--></gpx>")
        self.assert_pair_error(big, self.GOOD, gec.MSG_TOO_LARGE % "original")
        self.assert_pair_error(self.GOOD, big, gec.MSG_TOO_LARGE % "exported")

    def test_exactly_limit_accepted(self):
        filler = gec.MAX_FILE_BYTES - len(self.GOOD) - len(b"<!---->")
        exact = self.GOOD.replace(b"</gpx>", b"<!--" + b"x" * filler + b"--></gpx>")
        self.assertEqual(len(exact), gec.MAX_FILE_BYTES)
        self.report(exact, self.GOOD)

    def test_not_utf8(self):
        bad = self.GOOD.replace(b"Flag", b"Fl\xffg")
        self.assert_pair_error(bad, self.GOOD, gec.MSG_NOT_UTF8 % "original")
        self.assert_pair_error(self.GOOD, self.GOOD.decode().encode("utf-16"),
                               gec.MSG_NOT_UTF8 % "exported")

    def test_unreadable_inputs(self):
        good = self.write("good.gpx", self.GOOD)
        missing = os.path.join(self.dir, "%s-missing.gpx" % MARKER)
        self.assert_error([missing, good], gec.MSG_UNREADABLE % "original")
        self.assert_error([good, self.dir], gec.MSG_UNREADABLE % "exported")
        fifo = os.path.join(self.dir, "%s-fifo" % MARKER)
        os.mkfifo(fifo)
        self.assert_error([good, fifo], gec.MSG_UNREADABLE % "exported")

    def test_missing_and_extra_arguments(self):
        good = self.write("good.gpx", self.GOOD)
        self.assert_error([], gec.MSG_USAGE)
        self.assert_error([good], gec.MSG_USAGE)
        self.assert_error([good, good, "%s.gpx" % MARKER], gec.MSG_USAGE)
        self.assert_error(["--%s" % MARKER, good, good], gec.MSG_USAGE)

    def test_help(self):
        rc, out, err = self.run_cli("--help")
        self.assertEqual(rc, 0)
        self.assertIn("usage:", out)

    def test_markers_absent_on_success_and_findings(self):
        original = gpx([[pt("rtept", LAT, LON, FULL_RTE)]])
        exported = gpx([[pt("rtept", LAT, LON)]])
        rc, out, err = self.run_cli(*self.pair(original, exported))
        self.assertEqual(rc, 1)
        for secret in (MARKER, LAT, LON):
            self.assertNotIn(secret, out + err)


# --- Acceptance criterion 5 -------------------------------------------------

class TestSmoke(Workspace):
    def test_offline_read_only(self):
        original, exported = self.pair(gpx([route_points(2)], [[track_points(2)]]),
                                       gpx([route_points(2, [])], [[track_points(2)]]))
        before = (sha256(original), sha256(exported), self.listing())
        rc, out, _ = self.run_cli(original, exported)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["lost"]["name"], 2)
        self.run_cli(original, os.path.join(self.dir, "missing.gpx"))
        self.assertEqual((sha256(original), sha256(exported), self.listing()), before)

    def test_module_is_standard_library_only(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        imports = sorted({line.split()[1] for line in source.splitlines()
                          if line.startswith("import ") or line.startswith("from ")})
        self.assertEqual(imports, ["argparse", "decimal", "json", "os", "re", "stat", "sys",
                                   "xml.parsers.expat"])

    def test_tree_has_only_the_five_files(self):
        found = []
        for base, dirs, names in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            found += [os.path.relpath(os.path.join(base, n), ROOT) for n in names]
        self.assertEqual(sorted(found), [".gitignore", "02_SPEC.md", "README.md",
                                         "gpx_export_check.py",
                                         os.path.join("tests", "test_gpx_export_check.py")])


if __name__ == "__main__":
    unittest.main()
