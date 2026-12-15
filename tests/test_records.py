import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import records
from optics import analyze
import server


class RecordTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=patch.object(records,"EXPORT",Path(tmp.name).resolve())
        folder.start()
        self.addCleanup(folder.stop)

    def add(self,role,ts,y,x=None,ms=100,sim=True):
        x=x or [400.,500.,600.]
        checksum=hashlib.sha256(json.dumps([x,y],separators=(",",":")).encode()).hexdigest()
        d=dict(timestamp_ms=ts,source_id=1,pid=1,simulated=sim,devices=[{"model":"test"}],
               retrieved_utc="2026-12-15",xy_sha256=checksum,x_axis=dict(unit="nm"),y_axis=dict(unit="counts"),
               metadata=dict(integrationTimeSeconds=str(ms/1000),scansToAverage="1",boxcarWidth="0"))
        return records.save((d,x,y),role)["record_id"]

    def test_traversal(self):
        with self.assertRaises(ValueError):
            records.load("../x")

    def test_corruption(self):
        k=self.add("sample",1,[2.,3.,4.])
        (records.EXPORT/(k+".csv")).write_text("x,y\n1,2\n")
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            records.load(k)

    def test_requires_distinct_exposures(self):
        a=self.add("sample",1,[2.,3.,4.])
        with self.assertRaises(ValueError):
            server.oceanview_average([a,a])

    def test_forbid_mixed_grids_settings_and_sources(self):
        a=self.add("sample",1,[2.,3.,4.])
        for option in (dict(x=[401.,500.,600.]),dict(ms=20),dict(sim=False)):
            b=self.add("sample",2,[2.,3.,4.],**option)
            with self.subTest(option=option),self.assertRaises(ValueError):
                server.oceanview_average([a,b])

    def test_optical_mask_and_interpolation(self):
        a=self.add("sample",1,[6.,11.,15.])
        b=self.add("dark",2,[1.,1.,1.])
        c=self.add("reference",3,[11.,21.,2.])
        r=records.optical(a,b,c,1,[450,600])
        self.assertEqual(r["readings"][0]["percent"],50)
        self.assertIsNone(r["readings"][1]["absorbance"])
        self.assertEqual(r["valid_absorbance"],2)
        self.assertEqual(r["flags"]["reference_too_low"],1)
        with self.assertRaises(ValueError):
            records.optical(b,a,c,0)

    def test_averaging_zero_mean_and_sample_sd(self):
        a=self.add("sample",1,[1.,2.,3.])
        b=self.add("sample",2,[-1.,4.,5.])
        d=server.oceanview_average([a,b])
        with open(d["csv"],encoding="utf8") as f:
            table=list(csv.DictReader(f))
        self.assertEqual(table[0]["rsd_percent"],"")
        self.assertAlmostEqual(float(table[1]["sd_counts"]),2**0.5)

    def test_width_nonuniform(self):
        d=analyze([0.,1.,4.],[0.,4.,0.],[1.],[],1,0)
        self.assertEqual(d["peaks"][0]["half_prominence_width_nm"],2.)

    def test_cannot_modify_during_series(self):
        with patch.dict(server.JOB,state="running"):
            with self.assertRaises(ValueError):
                server.oceanview_configure(1,boxcar=1)
            with self.assertRaises(ValueError):
                server.oceanview_control(1,"pause")

    def test_record_list_roles(self):
        self.add("sample",1,[2.,3.,4.])
        b=self.add("dark",2,[1.,1.,1.])
        self.assertEqual([d["record_id"] for d in records.recent(10,"dark")],[b])
