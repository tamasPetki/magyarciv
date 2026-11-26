"""The streaming .xlsx reader behind the FIR student totals, and the World Heritage id parsing."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from pipeline.build.wonders import whole_site
from pipeline.sources.wonders import iter_xlsx, stitch

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


class TestWonders(unittest.TestCase):
    def test_iter_xlsx_by_header(self):
        shared = f'<sst {NS}><si><t>Kód</t></si><si><t>Szám</t></si><si><t>ELTE</t></si></sst>'
        sheet = (f'<worksheet {NS}><sheetData>'
                 '<row r="1"><c r="A1" t="s"><v>1</v></c><c r="C1" t="s"><v>0</v></c></row>'
                 '<row r="2"><c r="A2"><v>2.5</v></c><c r="B2"><v>9</v></c><c r="C2" t="s"><v>2</v></c></row>'
                 '<row r="3"><c r="A3"><v>3</v></c><c r="C3" t="inlineStr"><is><t>DE</t></is></c></row>'
                 '</sheetData></worksheet>')
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.xlsx"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("xl/sharedStrings.xml", shared)
                z.writestr("xl/worksheets/sheet1.xml", sheet)
            self.assertEqual(list(iter_xlsx(p, ["Kód", "Szám"])), [{"Kód": "ELTE", "Szám": "2.5"}, {"Kód": "DE", "Szám": "3"}])
            with self.assertRaises(ValueError):
                list(iter_xlsx(p, ["Nincs"]))

    def test_whole_site(self):
        self.assertEqual([whole_site(x) for x in ("758", "772rev", "400bis", "400-001", "1063-005")], ["758", "772", "400", None, None])

    def test_stitch(self):
        rings = stitch([[(0, 0), (1, 0)], [(1, 1), (1, 0)], [(1, 1), (0, 1), (0, 0)]])
        self.assertEqual(len(rings), 1)
        self.assertEqual(len(rings[0]), 4)


if __name__ == "__main__":
    unittest.main()
