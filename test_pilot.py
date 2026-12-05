import csv
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from pilot import COLUMNS, main, reconcile, render, sol_balance

START="2026-11-23T00:00:00Z"
END="2026-11-30T00:00:00Z"
SAMPLE=Path(__file__).resolve().parent/"examples"/"sol-quantity-sample.csv"


class PilotTests(unittest.TestCase):
    def supplied(self, rows=None, close="13.89998"):
        if rows is None:
            f=io.StringIO(SAMPLE.read_text(encoding="utf-8"))
        else:
            f=io.StringIO()
            w=csv.writer(f);w.writerow(COLUMNS);w.writerows(rows);f.seek(0)
        return reconcile(f,"12",close,START,END)

    def test_sample_and_escape_label(self):
        r=self.supplied()
        self.assertEqual((r["gross"],r["fees"],r["net"],r["closing"]),(1900000000,20000,1899980000,13899980000))
        self.assertEqual(r["rows"][2][3:6],(0,-5000,-5000))
        html=render(r,"<script>alert(1)</script>",True)
        self.assertNotIn("<script>",html)
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("https://",html)
        self.assertIn("실제 거래 기록이 아닙니다",html)
        self.assertIn("+1.89998 SOL",html)

    def test_one_lamport_mismatch(self):
        with self.assertRaisesRegex(ValueError,"종료 잔액 불일치"):
            self.supplied(close="13.899980001")

    def test_invalid_rows_fail_closed(self):
        a=[1,START,"A",0,0]
        for b in [[3,START,"B",0,0],[2,START,"A",0,0],[2,END,"B",0,0],
                  [2,START,"B","0.1",0],[2,START,"B",0,-5000],
                  [2,"2026-13-01T00:00:00Z","B",0,0],[2,START,"B",-13000000000,0]]:
            with self.subTest(row=b):
                with self.assertRaises(ValueError):self.supplied([a,b],close="12")
        with self.assertRaisesRegex(ValueError,"날짜순"):
            self.supplied([[1,"2026-11-23T01:00:00Z","B",0,0],[2,START,"A",0,0]],close="12")

    def test_exact_sol_precision(self):
        for x in ["-1","0.0000000001","2e-8","nan","1,000","18446744073.709551616"]:
            with self.subTest(x=x):
                with self.assertRaises(ValueError):sol_balance(x)
        self.assertEqual(sol_balance("0.000000001"),1)
        self.assertEqual(sol_balance("18446744073.709551615"),2**64-1)

    def test_empty_period(self):
        self.assertEqual(self.supplied([],close="12")["net"],0)

    def test_cli_rejects_mismatch_does_not_write_and_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp)/"customer.html"
            args=[str(SAMPLE),"--opening-sol","12","--closing-sol","13","--from",START,
                  "--until",END,"--label","샘플","--out",str(out)]
            with redirect_stderr(io.StringIO()),redirect_stdout(io.StringIO()):
                self.assertEqual(main(args),2)
                self.assertFalse(out.exists())
                args[4]="13.89998"
                self.assertEqual(main(args),0)
                before=out.read_bytes()
                self.assertEqual(main(args),2)
                self.assertEqual(out.read_bytes(),before)
