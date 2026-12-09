"""Shared structured report exports. Values are identical to the report viewer."""
from io import BytesIO
from xml.sax.saxutils import escape
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.chart import BarChart,LineChart,Reference
from openpyxl.utils import get_column_letter
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4,landscape
from reportlab.graphics.shapes import Drawing,Rect,String,Line,PolyLine
from .press_reports import METRICS,summary

GENERAL=[("serial","Serial number"),("model","Model number"),("part","Part number"),("started","Test start (IST)"),("ended","Test end (IST)"),("shift","Shift"),("operator","Operator name"),("repeat_no","Repeat number"),("cycle_seconds","Duration (s)")]
HEADERS=[label for _,label in GENERAL]+[label+" ("+unit+")" for label,unit in METRICS.values()]+["LH result","RH result","Overall result"]
KEYS=[k for k,_ in GENERAL]+list(METRICS)+["lh_result","rh_result","overall_result"]
def safe(v):
    return "'"+v if isinstance(v,str) and v.lstrip(" \t\r\n\ufeff").startswith(("=","+","-","@")) else v
def shown(v):
    if v is None:return "Not available"
    if type(v) is float:return f"{v:.3f}"
    return str(v)
def fill_sheet(book,name,headers,rows):
    ws=book.create_sheet(name);ws.append(headers)
    for row in rows:ws.append([safe(x) for x in row])
    for c in ws[1]:c.font=Font(bold=True,color="FFFFFF");c.fill=PatternFill("solid",fgColor="234D70");c.alignment=Alignment(wrap_text=True)
    ws.freeze_panes="A2";ws.auto_filter.ref=ws.dimensions
    for i,h in enumerate(headers,1):ws.column_dimensions[get_column_letter(i)].width=max(16,min(34,len(h)+4))
    return ws
def export_excel(rows,mode,filters):
    book=Workbook();book.remove(book.active)
    if mode in ("summary","spc"):
        s=summary(rows,{k:v for k,v in filters.items() if k!='demo_data'});c=s["counts"]
    if mode=="summary":
        fill_sheet(book,"Summary",["Metric","Value"],[[k,v] for k,v in c.items()]+[["Repeated serials",s["repeated_serials"]]]+[[f"Cycle {k} (s)",v] for k,v in s["cycle_seconds"].items()])
        gs=fill_sheet(book,"Production",["Group","Total","OK","NOT OK","Unknown","Incomplete","Pass %"],[[g[k] for k in ("label","total","ok","nok","unknown","incomplete","pass_rate")] for g in s["groups"]])
        if s["groups"]:
            chart=BarChart();chart.title="Production results";chart.add_data(Reference(gs,min_col=3,max_col=6,min_row=1,max_row=gs.max_row),titles_from_data=True);chart.set_categories(Reference(gs,min_col=1,min_row=2,max_row=gs.max_row));gs.add_chart(chart,"I2")
    elif mode=="spc":
        fill_sheet(book,"Measurement stats",["Parameter","Unit","N","Min","Mean","Max","SD","LCL","UCL","LSL","USL","Cp","Cpk"],[[m[k] for k in ("label","unit","n","min","mean","max","sd","lcl","ucl","lsl","usl","cp","cpk")] for m in s["measurements"].values()])
        for key,m in s["measurements"].items():
            ws=fill_sheet(book,key,["Serial","Start (IST)","Value","Mean","LCL","UCL","LSL","USL"],[[p["serial"],p["started"],p["value"],m["mean"],m["lcl"],m["ucl"],m["lsl"],m["usl"]] for p in m["points"]])
            if m["points"]:
                chart=LineChart();chart.title=m["label"]+" - preliminary I chart";chart.y_axis.title=m["unit"];chart.add_data(Reference(ws,min_col=3,max_col=8,min_row=1,max_row=ws.max_row),titles_from_data=True);chart.set_categories(Reference(ws,min_col=1,min_row=2,max_row=ws.max_row));ws.add_chart(chart,"J2")
    elif len(rows)==1:
        r=rows[0];fill_sheet(book,"General",["Parameter","Value"],[[label,r.get(k)] for k,label in GENERAL]+[["Overall result",r["overall_result"]]])
        fill_sheet(book,"Press results",["Parameter","Unit","LH","RH"],[["Press position","mm",r["lh_press_position"],r["rh_press_position"]],["Press load","N",r["lh_press_load"],r["rh_press_load"]],["Result","",r["lh_result"],r["rh_result"]]])
    fill_sheet(book,"Test records",HEADERS,[[r.get(k) for k in KEYS] for r in rows])
    fill_sheet(book,"Selection",["Filter","Value"],list(filters.items()) or [["Scope","All matching tests"]])
    stream=BytesIO();book.save(stream);return stream.getvalue()

def pdf_chart(m):
    d=Drawing(700,165);values=[p["value"] for p in m["points"]]
    if not values:return d
    limits=[m[k] for k in ("mean","ucl","lcl","lsl","usl") if m[k] is not None]
    lo=min(values+limits);hi=max(values+limits);span=hi-lo or 1
    lo-=span*.07;hi+=span*.07
    y=lambda v:25+115*(v-lo)/(hi-lo)
    x=lambda i:55+615*i/max(1,len(values)-1)
    d.add(Rect(55,25,615,115,strokeColor=colors.HexColor("#CBD5E1"),fillColor=None))
    for k,color in (("mean","#16805A"),("ucl","#C2413A"),("lcl","#C2413A"),("lsl","#B8860B"),("usl","#B8860B")):
        if m[k] is not None:
            yy=y(m[k]);d.add(Line(55,yy,670,yy,strokeColor=colors.HexColor(color),strokeDashArray=[4,3]));d.add(String(2,yy-3,k.upper(),fontSize=8,fillColor=colors.HexColor(color)))
    if len(values)>1:d.add(PolyLine([(x(i),y(v)) for i,v in enumerate(values)],strokeColor=colors.HexColor("#176BAB"),strokeWidth=1.2))
    else:d.add(Rect(x(0)-2,y(values[0])-2,4,4,fillColor=colors.HexColor("#176BAB"),strokeColor=None))
    d.add(String(55,7,"Chronological test sequence  |  "+m["unit"],fontSize=9))
    return d

def production_chart(groups):
    d=Drawing(700,180)
    if not groups:return d
    # Keep PDF overview readable; full groups remain in the table.
    selected=groups[:30];mx=max(g["total"] for g in selected) or 1;w=610/len(selected)
    for i,g in enumerate(selected):
        x=60+i*w;bottom=22
        for key,col in (("ok","#21875D"),("nok","#C2413A"),("unknown","#8794A4"),("incomplete","#C69028")):
            h=125*g[key]/mx;d.add(Rect(x,bottom,max(1,w-4),h,fillColor=colors.HexColor(col),strokeColor=None));bottom+=h
        if len(selected)<=12:d.add(String(x,8,str(g["label"])[:12],fontSize=8))
    d.add(String(55,164,"OK / NOT OK / Unknown / Incomplete (first 30 groups)",fontSize=10))
    return d

def export_pdf(rows,mode,filters):
    stream=BytesIO();styles=getSampleStyleSheet();body=styles["BodyText"]
    doc=SimpleDocTemplate(stream,pagesize=landscape(A4),leftMargin=32,rightMargin=32,topMargin=30,bottomMargin=30,title="Bearing Press Test Rig report")
    story=[Paragraph("DYNASPEDE | SML Mahindra",styles["Heading2"]),Paragraph("Bearing Press Test Rig - "+({"summary":"Production Summary","spc":"SPC Analysis"}.get(mode,"Test Report")),styles["Title"])]
    def para(v):return Paragraph(escape(shown(v)),body)
    def table(head,data,widths=None):
        t=Table([[para(v) for v in head]]+[[para(v) for v in r] for r in data],colWidths=widths,repeatRows=1,hAlign="LEFT")
        t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#DCE8F3")),("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F4F7FA")]),("GRID",(0,0),(-1,-1),.3,colors.HexColor("#D1D5DB"))]))
        story.extend([t,Spacer(1,10)])
    if filters.get("demo_data"):story.append(Paragraph("DEMO DATA - SYNTHETIC - NOT FOR PRODUCTION",styles["Heading1"]))
    story.append(Paragraph(escape("Selection: "+(", ".join(f"{k}: {v}" for k,v in filters.items()) or "All matching tests")),body))
    if mode in ("summary","spc"):
        s=summary(rows,{k:v for k,v in filters.items() if k!='demo_data'});c=s["counts"]
    if mode=="summary":
        table(["Total","OK","NOT OK","Unknown","Incomplete","Pass %"],[[c[k] for k in ("total","ok","nok","unknown","incomplete","pass_rate")]])
        story.append(production_chart(s["groups"]))
        table(["Group","Total","OK","NOT OK","Unknown","Incomplete","Pass %"],[[g[k] for k in ("label","total","ok","nok","unknown","incomplete","pass_rate")] for g in s["groups"]])
    elif mode=="spc":
        for m in s["measurements"].values():
            story.append(Paragraph(escape(m["label"]+" ("+m["unit"]+")"),styles["Heading2"]))
            table(["N","Min","Mean","Max","LCL","UCL","LSL","USL","Cp","Cpk"],[[m[k] for k in ("n","min","mean","max","lcl","ucl","lsl","usl","cp","cpk")]])
            story.append(pdf_chart(m))
        story.append(Paragraph("Preliminary Individuals chart; control limits estimated from moving ranges. Capability indices require a stable homogeneous process and valid specification limits.",body))
    elif len(rows)==1:
        r=rows[0];table(["General information","Value"],[[label,r.get(k)] for k,label in GENERAL],[180,450])
        table(["Parameter","Unit","LH","RH"],[["Press position","mm",r["lh_press_position"],r["rh_press_position"]],["Press load","N",r["lh_press_load"],r["rh_press_load"]],["Result","",r["lh_result"],r["rh_result"]]])
        story.append(Paragraph("Overall result: "+escape(r["overall_result"]),styles["Heading1"]))
    else:
        keys=["serial","model","started","shift","lh_press_position","rh_press_position","lh_press_load","rh_press_load","lh_result","rh_result","overall_result"]
        table(["Serial","Model","Start IST","Shift","LH mm","RH mm","LH N","RH N","LH result","RH result","Overall"],[[r.get(k) for k in keys] for r in rows],[65,65,100,38,62,62,62,62,65,65,66])
    if not rows:story.append(Paragraph("No matching tests",body))
    def footer(c,d):c.setFont("Helvetica",8);c.drawString(32,15,"DYNASPEDE | Bearing Press Test Rig");c.drawRightString(810,15,"Page "+str(d.page))
    doc.build(story,onFirstPage=footer,onLaterPages=footer);return stream.getvalue()
