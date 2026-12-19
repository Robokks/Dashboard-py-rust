"""Report tag types and addresses must follow the active PLC map."""
import struct
import unittest
from io import BytesIO
from openpyxl import Workbook,load_workbook
from desktop.plc.plc_engineering import export_plc_map,import_plc_map
from desktop.plc.tag_group_workbook import import_group
from desktop.plc.real_slmp import RealPLC
from desktop.plc.tag_editor import normalize_word_type,validate_map

def report_row(name,addr,kind,source):
    return dict(sheet="Report",name=name,address=addr,type=kind,count=1,source=source)

class ReportTagTypeTests(unittest.TestCase):
    def test_integer_and_real_values_follow_mapping(self):
        rows=[report_row("Overall","D810","int16","overall_result"),
              report_row("LH","D811","uint16","lh_result"),
              report_row("RH","D812","int32","rh_result"),
              report_row("Position","D814","real32","lh_press_position"),
              report_row("Load","D816","uint32","lh_press_load")]
        plc=RealPLC({"blocks":{},"rows":rows})
        words=[1,2,0,0,*struct.unpack("<HH",struct.pack("<f",119.75)),4500,0]
        plc.memory={("D",810+i):v for i,v in enumerate(words)}
        plc.acquisition.status["Report"]["quality"]="good"
        data=plc.report({})
        self.assertEqual(data,{"Overall":1,"LH":2,"RH":0,"Position":119.75,"Load":4500})
        self.assertIs(type(data["Overall"]),int)
        self.assertIs(type(data["RH"]),int)
        self.assertIs(type(data["Position"]),float)
        self.assertIs(type(data["Load"]),int)
    def test_address_and_type_can_change_without_code(self):
        row=report_row("Overall","D2222","uint32","overall_result")
        plc=RealPLC({"blocks":{},"rows":[row]})
        plc.memory={("D",2222):2,("D",2223):0}
        plc.acquisition.status["Report"]["quality"]="good"
        self.assertEqual(plc.report({}),{"Overall":2})
    def test_report_word_width_and_excel_aliases(self):
        self.assertEqual(normalize_word_type("INTEGER"),"int16")
        self.assertEqual(normalize_word_type("DINT"),"int32")
        self.assertEqual(normalize_word_type("REAL32"),"real32")
        a=report_row("A","D101","int16","overall_result")
        b=report_row("B","D102","uint16","lh_result")
        validate_map({"blocks":{},"rows":[a,b]},partial=True)
        with self.assertRaisesRegex(ValueError,"Overlapping Report"):
            validate_map({"blocks":{},"rows":[{**a,"type":"int32"},b]},partial=True)

    def test_excel_import_preserves_selected_numeric_types(self):
        wb=Workbook();ws=wb.active;ws.title="Report"
        ws.append(["name","address","type","count","source"])
        ws.append(["Overall","D101","INTEGER",1,"overall_result"])
        ws.append(["LH","D102","UINT16",1,"lh_result"])
        ws.append(["Position","D103","REAL32",1,"lh_press_position"])
        out=BytesIO();wb.save(out);wb.close()
        mapped=import_group(out.getvalue(),"hardware","Report",{"blocks":{},"rows":[]},"replace")["value"]
        self.assertEqual([r["type"] for r in mapped["rows"]],["int16","uint16","real32"])
        full=load_workbook(BytesIO(export_plc_map(mapped,partial=True)))
        full["Report"]["D2"]="INTEGER"
        out=BytesIO();full.save(out);full.close()
        self.assertEqual(import_plc_map(out.getvalue(),partial=True),mapped)

if __name__=="__main__":unittest.main()
