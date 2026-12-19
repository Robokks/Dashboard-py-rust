"""Hidden report fields are retained in storage for traceability."""
from io import BytesIO
import unittest
from openpyxl import load_workbook
from desktop.recording import press_reports, report_exports

class ReportWithoutPartTests(unittest.TestCase):
    def setUp(self):
        self.row=press_reports.inspection({"general":{"id":"test-id","serial":"SERIAL-001","model":"Standard",
            "part":"HIDDEN-PART-123","started":"2026-12-19T10:00:00+05:30","ended":"2026-12-19T10:01:00+05:30",
            "shift":"A","operator":"Operator","repeat_no":2},
            "report":[{"report_sources":{"overall_result":1,"lh_result":1,"rh_result":1,
            "lh_press_position":10,"rh_press_position":11,"lh_press_load":100,"rh_press_load":110}}]})
    def check_excel(self,mode):
        wb=load_workbook(BytesIO(report_exports.export_excel([self.row],mode,{"repeat_no":2})))
        try:
            values=[str(cell.value) for ws in wb for row in ws for cell in row if cell.value is not None]
            text=" ".join(values)
            self.assertNotIn("HIDDEN-PART-123",text)
            self.assertNotIn("Part number",text)
            self.assertIn("SERIAL-001",text)
            self.assertIn("Duration (s)",text)
            if mode=="reports":
                self.assertNotIn("Repeat number",text)
                self.assertNotIn("Repeat No",text)
            else:self.assertIn("Repeat number",text)
            self.assertEqual(self.row["repeat_no"],2)
        finally:wb.close()
    def check_pdf(self,mode):
        try:from pypdf import PdfReader
        except ImportError:self.skipTest("Optional PDF text extraction dependency is unavailable")
        text=" ".join(p.extract_text() for p in PdfReader(BytesIO(report_exports.export_pdf([self.row],mode,{"repeat_no":2}))).pages)
        self.assertNotIn("HIDDEN-PART-123",text)
        self.assertNotIn("Part number",text)
        self.assertNotIn("\nPart\n",text)
        self.assertIn("SERIAL-001",text)
        self.assertIn("Duration (s)",text)
        if mode=="reports":self.assertNotIn("Repeat",text)
        else:self.assertIn("Repeat",text)
        self.assertEqual(self.row["repeat_no"],2)
    def test_individual_excel(self):self.check_excel("reports")
    def test_summary_excel(self):self.check_excel("summary")
    def test_individual_pdf(self):self.check_pdf("reports")
    def test_summary_pdf(self):self.check_pdf("summary")

if __name__=="__main__":unittest.main()
