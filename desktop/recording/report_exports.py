"""Shared structured report exports. Values are identical to the report viewer."""
from io import BytesIO
from pathlib import Path
from datetime import datetime
import math
from reportlab.lib.utils import ImageReader
from xml.sax.saxutils import escape
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.worksheet.page import PageMargins
from openpyxl.chart import BarChart,LineChart,Reference,ScatterChart,Series
from openpyxl.utils import get_column_letter
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.pagesizes import A4,landscape
from reportlab.lib.enums import TA_CENTER
from reportlab.graphics.shapes import Drawing,Rect,String,Line,PolyLine
from .press_reports import METRICS,summary

GENERAL=[("serial","Serial number"),("model","Model"),("variant","Model variant"),("started","Test start (IST)"),("ended","Test end (IST)"),("shift","Shift"),("operator","Operator name"),("repeat_no","Repeat number"),("cycle_seconds","Duration (s)")]
HEADERS=[label for _,label in GENERAL]+[label+" ("+unit+")" for label,unit in METRICS.values()]+["LH result","RH result","Overall result"]
KEYS=[k for k,_ in GENERAL]+list(METRICS)+["lh_result","rh_result","overall_result"]
LOGO=Path(__file__).resolve().parents[2]/"frontend"/"sml-mahindra.png"
NAVY="17354D"
MUTED="526779"
LIGHT="EDF3F7"
LINE="CED9E2"
TITLES={"reports":"Bearing Press Test Report","summary":"Production Summary Report","spc":"SPC Analysis Report"}

def safe(v):
    if isinstance(v,list):v=", ".join(map(str,v))
    return "'"+v if isinstance(v,str) and v.lstrip(" \t\r\n\ufeff").startswith(("=","+","-","@")) else v

def date_label(v):
    if not v:return "Not available"
    try:return datetime.fromisoformat(v).strftime("%d-%b-%Y %H:%M:%S")
    except (ValueError,TypeError):return str(v)

def shown(v):
    if v is None or v=="":return "Not available"
    if type(v) is float:return f"{v:,.3f}"
    return str(v)

def value_for(k,v):
    return date_label(v) if k in ("started","ended") else ("--" if k=="variant" and not v else v)

def status_style(v):
    if v=="OK":return ("DDF3E8","17633E")
    if v=="NOT OK":return ("FCE4E4","A1262B")
    return ("EEF1F4","526779")

def band(cell,text,bg=NAVY,fg="FFFFFF",size=11,bold=True,center=False):
    cell.value=safe(text);cell.font=Font(name="Calibri",size=size,bold=bold,color=fg)
    cell.fill=PatternFill("solid",fgColor=bg);cell.alignment=Alignment(horizontal="center" if center else "left",vertical="center",wrap_text=True)

def merged(ws,r,c1,c2,text,*,bg="FFFFFF",fg=NAVY,bold=False,size=11,center=False):
    if c1!=c2:ws.merge_cells(start_row=r,start_column=c1,end_row=r,end_column=c2)
    for c in range(c1,c2+1):
        ws.cell(r,c).fill=PatternFill("solid",fgColor=bg)
        ws.cell(r,c).border=Border(bottom=Side(style="hair",color=LINE))
    band(ws.cell(r,c1),text,bg,fg,size,bold,center)
    return ws.cell(r,c1)

def brand(ws,title,cols,demo=False):
    end=get_column_letter(cols)
    ws.sheet_view.showGridLines=False
    for row,height in ((1,22),(2,23),(3,18),(4,22)):ws.row_dimensions[row].height=height
    ws.merge_cells("A1:B3")
    if LOGO.is_file():
        logo=ExcelImage(str(LOGO))
        scale=min(128/logo.width,58/logo.height);logo.width*=scale;logo.height*=scale
        ws.add_image(logo,"A1")
    else:band(ws["A1"],"SML Mahindra","FFFFFF",NAVY,13,True)
    ws.merge_cells(start_row=1,start_column=3,end_row=2,end_column=cols)
    band(ws["C1"],title,"FFFFFF",NAVY,19,True,True)
    merged(ws,3,3,cols,"Bearing Press Test Rig  |  Inspection & Quality Records",bg="FFFFFF",fg=MUTED,size=10,center=True)
    merged(ws,4,1,cols,"DEMO DATA — SYNTHETIC / NOT FOR PRODUCTION" if demo else "SML MAHINDRA  |  TEST RECORD",bg="FFF2D6" if demo else LIGHT,fg="805509" if demo else NAVY,size=10,bold=True,center=True)
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.orientation="landscape";ws.page_setup.paperSize=ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
    ws.page_margins=PageMargins(left=.3,right=.3,top=.4,bottom=.4,header=.15,footer=.15)
    ws.print_options.horizontalCentered=True
    ws.oddFooter.left.text="SML Mahindra | Bearing Press Test Rig"
    ws.oddFooter.right.text="Page &P of &N"
    ws.print_title_rows="1:5"

def fill_sheet(book,name,headers,rows,demo=False):
    ws=book.create_sheet(name);cols=max(4,len(headers))
    titles={"Summary":TITLES["summary"],"Production":"Grouped Production Results","Measurement stats":TITLES["spc"],"Test records":"Detailed Test Records","Selection":"Report Selection"}
    brand(ws,titles.get(name,METRICS[name][0].title() if name in METRICS else name),cols,demo)
    for i,h in enumerate(headers,1):
        band(ws.cell(5,i),h);ws.column_dimensions[get_column_letter(i)].width=max(17,min(36,len(h)+5))
    ws.row_dimensions[5].height=30
    for ri,row in enumerate(rows,6):
        for ci,v in enumerate(row,1):
            cell=ws.cell(ri,ci,safe(v));cell.font=Font(name="Calibri",size=11,color=NAVY)
            cell.fill=PatternFill("solid",fgColor="FFFFFF" if ri%2==0 else LIGHT)
            cell.alignment=Alignment(vertical="center",wrap_text=True)
            if type(v) is float:cell.number_format='#,##0.000'
            if isinstance(v,str) and v in ("OK","NOT OK","Not available","Incomplete","Not tested"):
                bg,fg=status_style(v);band(cell,v,bg,fg,11,True,True)
        ws.row_dimensions[ri].height=21
    ws.freeze_panes="A6"
    ws.auto_filter.ref=f"A5:{get_column_letter(len(headers))}{max(5,ws.max_row)}"
    ws.print_area=f"A1:{get_column_letter(cols)}{max(5,ws.max_row)}"
    return ws

def inspection_sheet(book,r,demo):
    ws=book.create_sheet("Test Report")
    for col in range(1,9):ws.column_dimensions[get_column_letter(col)].width=12.5
    brand(ws,TITLES["reports"],8,demo)
    ws.page_setup.orientation="portrait";ws.page_setup.fitToHeight=1
    def section(row,title):
        ws.row_dimensions[row].height=24;merged(ws,row,1,8,title,bg=NAVY,fg="FFFFFF",bold=True)
    section(6,"GENERAL TEST INFORMATION")
    pairs=[(("Serial number","serial"),("Model","model")),
           (("Test start (IST)","started"),("Test end (IST)","ended")),
           (("Shift","shift"),("Operator name","operator")),
           (("Duration (s)","cycle_seconds"),("Model variant","variant"))]
    for ri,pair in enumerate(pairs,7):
        ws.row_dimensions[ri].height=33 if ri==8 else 28
        for side,item in enumerate(pair):
            if item is None:continue
            label,k=item;col=1+side*4
            merged(ws,ri,col,col+1,label,bg=LIGHT,fg=MUTED,bold=True,size=10)
            v=value_for(k,r.get(k))
            cell=merged(ws,ri,col+2,col+3,shown(v) if v is None else v,bold=True,size=11)
            if k=="cycle_seconds" and type(v) in (float,int):cell.number_format="0.000"
    section(13,"BEARING PRESS INSPECTION RESULTS")
    ws.row_dimensions[14].height=23
    for c1,c2,h in ((1,4,"Parameter"),(5,6,"LH"),(7,8,"RH")):merged(ws,14,c1,c2,h,bg=LIGHT,fg=NAVY,bold=True,center=c1>1)
    for ri,label,lk,rk in ((15,"Press position (mm)","lh_press_position","rh_press_position"),(16,"Load (N)","lh_press_load","rh_press_load"),(17,"Result","lh_result","rh_result")):
        ws.row_dimensions[ri].height=29
        merged(ws,ri,1,4,label,bold=True)
        for c1,c2,k in ((5,6,lk),(7,8,rk)):
            v=r.get(k);bg,fg=status_style(v) if ri==17 else ("FFFFFF",NAVY)
            cell=merged(ws,ri,c1,c2,shown(v) if v is None else v,bg=bg,fg=fg,bold=True,center=True)
            if ri!=17 and type(v) in (int,float):cell.number_format="#,##0.000"
    ws.row_dimensions[19].height=36
    merged(ws,19,1,4,"OVERALL TEST RESULT",bg=LIGHT,fg=NAVY,bold=True,size=12)
    bg,fg=status_style(r.get("overall_result"));merged(ws,19,5,8,shown(r.get("overall_result")),bg=bg,fg=fg,bold=True,size=17,center=True)
    ws.row_dimensions[21].height=25
    merged(ws,21,1,8,r.get("status_detail","Recorded test result")+" • IST",bg="FFFFFF",fg=MUTED,size=10,center=True)
    ws.print_area="A1:H21";ws.freeze_panes=None;ws.print_title_rows=None
    return ws

def export_excel(rows,mode,filters):
    book=Workbook();book.remove(book.active);book.properties.creator="SML Mahindra";book.properties.title=TITLES[mode]
    demo=bool(filters.get("demo_data"))
    if mode in ("summary","spc"):
        s=summary(rows,{k:v for k,v in filters.items() if k!='demo_data'});c=s["counts"]
    if mode=="summary":
        fill_sheet(book,"Summary",["Metric","Value"],[[k.replace("_"," ").title(),v] for k,v in c.items()]+[["Repeated serials",s["repeated_serials"]]]+[[f"Cycle {k} (s)",v] for k,v in s["cycle_seconds"].items()],demo)
        gs=fill_sheet(book,"Production",["Group","Total","OK","NOT OK","Unknown","Incomplete","Not tested","Pass %"],[[g[k] for k in ("label","total","ok","nok","unknown","incomplete","not_tested","pass_rate")] for g in s["groups"]],demo)
        if s["groups"] and filters.get("presentation")!="table":
            chart=BarChart();chart.title="Production results";chart.grouping="stacked";chart.overlap=100;chart.y_axis.title="Tests";chart.add_data(Reference(gs,min_col=3,max_col=7,min_row=5,max_row=gs.max_row),titles_from_data=True);chart.set_categories(Reference(gs,min_col=1,min_row=6,max_row=gs.max_row))
            for series,col in zip(chart.series,("21875D","C2413A","8794A4","C69028","64748B")):series.graphicalProperties.solidFill=col
            gs.add_chart(chart,"I5");gs.print_area=f"A1:Q{max(gs.max_row,22)}"
        if s["quality_trend"]:
            a=s["quality_trend"];failed=a["outcome"]=="nok";label="Failure" if failed else "Pass"
            ws=fill_sheet(book,label+" trend",["Time (IST)","Total","OK","NOT OK","Unknown","Incomplete","Not tested","Pass %","Failure %"],[[g[k] for k in ("label","total","ok","nok","unknown","incomplete","not_tested","pass_rate","failure_rate")] for g in a["groups"]],demo)
            if a["groups"] and filters.get("presentation")!="table":
                for col,title,anchor,is_rate in ((4 if failed else 3,label+" count","K5",False),(9 if failed else 8,label+" rate (%)","K21",True)):
                    chart=LineChart() if is_rate else BarChart();chart.title=title;chart.add_data(Reference(ws,min_col=col,min_row=5,max_row=ws.max_row),titles_from_data=True);chart.set_categories(Reference(ws,min_col=1,min_row=6,max_row=ws.max_row))
                    if is_rate:chart.y_axis.scaling.min=0;chart.y_axis.scaling.max=100;chart.display_blanks="gap";chart.series[0].marker.symbol="circle"
                    ws.add_chart(chart,anchor)
                ws.print_area=f"A1:S{max(ws.max_row,38)}"
        if s["failure"]:
            a=s["failure"]
            fill_sheet(book,"Failure breakdown",["Parameter","Measurements","Assessed","NOT OK","Outside recorded limits"],[[m[k] for k in ("label","recorded","assessed","confirmed","outside")] for m in a["parameters"]],demo)
            fill_sheet(book,"Failure evidence",["Serial","Start (IST)","Shift","Parameter","Actual","Unit","Lower limit","Upper limit","Recorded result","Limit result","Evidence","Overall"],[[r["serial"],date_label(r["started"]),r["shift"],r["parameter"],r["value"],r["unit"],r["lower"],r["upper"],r["feedback"],r["limit_result"],r["evidence_note"],r["overall"]] for r in a["events"]],demo)
            fill_sheet(book,"Cause not recorded",["Serial","Start (IST)","Shift","Failed side","Reason"],[[r["serial"],date_label(r["started"]),r["shift"],r["side"],r["reason"]] for r in a["unidentified"]],demo)
            days=sorted({p["date"] for m in a["parameters"] for p in m["daily"]})
            daily=[(day,sum(p["confirmed"] for m in a["parameters"] for p in m["daily"] if p["date"]==day),sum(p["outside"] for m in a["parameters"] for p in m["daily"] if p["date"]==day)) for day in days]
            ws=fill_sheet(book,"Daily failure trend",["Date","Parameter NOT OK","Outside recorded limits"],daily,demo)
            if days and filters.get("presentation")!="table":
                chart=LineChart();chart.title="Daily parameter failure events";chart.y_axis.title="Events";chart.add_data(Reference(ws,min_col=2,max_col=3,min_row=5,max_row=ws.max_row),titles_from_data=True);chart.set_categories(Reference(ws,min_col=1,min_row=6,max_row=ws.max_row));ws.add_chart(chart,"E5");ws.print_area=f"A1:M{max(ws.max_row,22)}"
            for m in a["parameters"]:
                ws=fill_sheet(book,"Trend "+m["key"],["Serial","Start (IST)","Actual ("+m["unit"]+")","Recorded LSL","Recorded USL","NOT OK actual","Outside limits actual"],[[p["serial"],date_label(p["started"]),p["value"],p["lower"],p["upper"],p["value"] if p["feedback"]=="NOT OK" else None,p["value"] if p["outside"] else None] for p in m["points"]],demo)
                if m["points"] and filters.get("presentation")!="table":
                    chart=LineChart();chart.title=m["label"]+" - final measurements";chart.y_axis.title=m["unit"];chart.add_data(Reference(ws,min_col=3,max_col=7,min_row=5,max_row=ws.max_row),titles_from_data=True);chart.set_categories(Reference(ws,min_col=1,min_row=6,max_row=ws.max_row))
                    for series,col in zip(chart.series,("347DB7","B8860B","B8860B","C2413A","D89122")):series.graphicalProperties.line.solidFill=col
                    for series,col in zip(chart.series[-2:],("C2413A","D89122")):
                        series.graphicalProperties.line.noFill=True;series.marker.symbol="circle";series.marker.size=5;series.marker.graphicalProperties.solidFill=col;series.marker.graphicalProperties.line.solidFill=col
                    ws.add_chart(chart,"I5");ws.print_area=f"A1:Q{max(ws.max_row,22)}"
            fill_sheet(book,"Failure notes",["Note","Value"],[["Interpretation",a["note"]],["Overall NOT OK",a["overall_nok"]],["Cause not recorded",len(a["unidentified"])]],demo)
    elif mode=="spc":
        fill_sheet(book,"Measurement stats",["Parameter","Unit","N","Min","Mean","Max","SD","LCL","UCL","LSL","USL","Cp","Cpk"],[[m[k] for k in ("label","unit","n","min","mean","max","sd","lcl","ucl","lsl","usl","cp","cpk")] for m in s["measurements"].values()],demo)
        for key,m in s["measurements"].items():
            ws=fill_sheet(book,key,["Serial","Start (IST)","Value","Mean","LCL","UCL","LSL","USL"],[[p["serial"],date_label(p["started"]),p["value"],m["mean"],m["lcl"],m["ucl"],m["lsl"],m["usl"]] for p in m["points"]],demo)
            if m["points"] and filters.get("presentation")!="table":
                chart=LineChart();chart.title=m["label"]+" - preliminary I chart";chart.y_axis.title=m["unit"];chart.add_data(Reference(ws,min_col=3,max_col=8,min_row=5,max_row=ws.max_row),titles_from_data=True);chart.set_categories(Reference(ws,min_col=1,min_row=6,max_row=ws.max_row));ws.add_chart(chart,"J5");ws.print_area=f"A1:R{max(ws.max_row,22)}"
    elif len(rows)==1:
        inspection_sheet(book,rows[0],demo)
        if "servo_curves" in rows[0]:
            for side,curve in rows[0]["servo_curves"].items():
                ws=book.create_sheet(side.upper()+" Distance Load")
                ws.append(["Distance (mm)","Load (N)"])
                if demo:ws["D1"]="SYNTHETIC DEMO — NOT FOR PRODUCTION"
                points=curve["points"]
                if not points:
                    ws.append([curve["status"]])
                    continue
                for point in points:ws.append(point)
                chart=ScatterChart();chart.title=side.upper()+" Servo Press"+(" (DEMO)" if demo else "")
                chart.x_axis.title="Distance (mm)";chart.y_axis.title="Load (N)"
                x=Reference(ws,min_col=1,min_row=2,max_row=ws.max_row)
                y=Reference(ws,min_col=2,min_row=2,max_row=ws.max_row)
                series=Series(y,x,title="Load")
                series.graphicalProperties.line.solidFill="1769B0" if side=="lh" else "B56B16"
                if len(points)==1:series.marker.symbol="circle"
                chart.series.append(series);chart.legend=None
                ws.column_dimensions["A"].width=22;ws.column_dimensions["B"].width=18
                ws.add_chart(chart,"D2")
    # Repeat remains available for selection and traceability, but is not printed
    # anywhere in individual report workbooks.
    columns=[(k,h) for k,h in zip(KEYS,HEADERS) if mode!="reports" or k!="repeat_no"]
    fill_sheet(book,"Test records",[h for k,h in columns],[[value_for(k,r.get(k)) for k,h in columns] for r in rows],demo)
    fill_sheet(book,"Selection",["Filter","Value"],[[k.replace("_"," ").title(),v] for k,v in filters.items() if mode!="reports" or k!="repeat_no"] or [["Scope","All matching tests"]],demo)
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
        for key,col in (("ok","#21875D"),("nok","#C2413A"),("unknown","#8794A4"),("incomplete","#C69028"),("not_tested","#64748B")):
            h=125*g[key]/mx;d.add(Rect(x,bottom,max(1,w-4),h,fillColor=colors.HexColor(col),strokeColor=None));bottom+=h
        if len(selected)<=12:d.add(String(x,8,str(g["label"])[:12],fontSize=8))
    d.add(String(55,164,"OK / NOT OK / Unknown / Incomplete / Not tested (first 30 groups)",fontSize=10))
    return d

def failure_plot(m):
    d=Drawing(700,160)
    points=m["points"]
    if not points:
        d.add(String(20,80,"No recorded measurements",fontSize=11));return d
    vals=[p[k] for p in points for k in ("value","lower","upper") if p[k] is not None]
    lo=min(vals);hi=max(vals);span=hi-lo or 1;lo-=span*.08;hi+=span*.08
    x=lambda i:58+610*i/max(1,len(points)-1)
    y=lambda v:25+110*(v-lo)/(hi-lo)
    for i in range(5):
        v=lo+(hi-lo)*i/4;yy=y(v)
        d.add(Line(58,yy,668,yy,strokeColor=colors.HexColor("#CED9E2")))
        d.add(String(2,yy-3,f"{v:.2f}",fontSize=8))
    for key,col in (("value","#347DB7"),("lower","#B8860B"),("upper","#B8860B")):
        segment=[]
        for i,p in enumerate(points):
            if p[key] is None:
                if len(segment)>1:d.add(PolyLine(segment,strokeColor=colors.HexColor(col),strokeWidth=1))
                segment=[]
            else:segment.append((x(i),y(p[key])))
        if len(segment)>1:d.add(PolyLine(segment,strokeColor=colors.HexColor(col),strokeWidth=1))
    for i,p in enumerate(points):
        fail=p["feedback"]=="NOT OK";outside=p["outside"]
        if fail or outside or len(points)==1:
            col="#C2413A" if fail else "#B8860B" if outside else "#347DB7"
            d.add(Rect(x(i)-2,y(p["value"])-2,4,4,strokeColor=None,fillColor=colors.HexColor(col)))
    d.add(String(58,9,"Blue: actual | Red: NOT OK | Amber: recorded limits / violations | Chronological final measurements ("+m["unit"]+")",fontSize=8))
    return d

def failure_daily_plot(a):
    d=Drawing(700,160);days=sorted({p["date"] for m in a["parameters"] for p in m["daily"]})
    if not days:return d
    series=[[sum(p[k] for m in a["parameters"] for p in m["daily"] if p["date"]==day) for day in days] for k in ("confirmed","outside")]
    mx=max(1,*[n for vals in series for n in vals]);x=lambda i:58+610*i/max(1,len(days)-1);y=lambda v:25+110*v/mx
    for i in range(5):
        v=mx*i/4;d.add(Line(58,y(v),668,y(v),strokeColor=colors.HexColor("#CED9E2")));d.add(String(20,y(v)-3,f"{v:g}",fontSize=8))
    for vals,col in zip(series,("#C2413A","#B8860B")):
        coords=[(x(i),y(v)) for i,v in enumerate(vals)]
        if len(coords)>1:d.add(PolyLine(coords,strokeColor=colors.HexColor(col),strokeWidth=1.5))
        else:d.add(Rect(coords[0][0]-2,coords[0][1]-2,4,4,strokeColor=None,fillColor=colors.HexColor(col)))
    d.add(String(58,12,days[0],fontSize=8));d.add(String(610,12,days[-1],fontSize=8))
    d.add(String(58,145,"Daily parameter events - red: NOT OK | amber: outside recorded limits",fontSize=10))
    return d

def servo_curve_drawing(side,points,width):
    """Plot actual XY samples in original acquisition order."""
    d=Drawing(width,155)
    xmin=min(p[0] for p in points);xmax=max(p[0] for p in points)
    ymin=min(p[1] for p in points);ymax=max(p[1] for p in points)
    if xmin==xmax:xmin-=.5;xmax+=.5
    if ymin==ymax:ymin-=.5;ymax+=.5
    left,right,bottom,top=70,width-16,32,126
    def X(v):return left+(v-xmin)/(xmax-xmin)*(right-left)
    def Y(v):return bottom+(v-ymin)/(ymax-ymin)*(top-bottom)
    d.add(String(width/2,140,side.upper()+" Servo Press",textAnchor="middle",fontSize=10))
    for i in range(5):
        x=xmin+(xmax-xmin)*i/4;y=ymin+(ymax-ymin)*i/4
        d.add(Line(X(x),bottom,X(x),top,strokeColor=colors.lightgrey,strokeWidth=.4))
        d.add(Line(left,Y(y),right,Y(y),strokeColor=colors.lightgrey,strokeWidth=.4))
        d.add(String(X(x),bottom-12,f"{x:.2f}",textAnchor="middle",fontSize=8))
        d.add(String(left-4,Y(y)-3,f"{y:.1f}",textAnchor="end",fontSize=8))
    d.add(Line(left,bottom,right,bottom));d.add(Line(left,bottom,left,top))
    d.add(String((left+right)/2,5,"Distance (mm)",textAnchor="middle",fontSize=9))
    d.add(String(3,top+4,"Load (N)",fontSize=9))
    color=colors.HexColor("#1769B0" if side=="lh" else "#B56B16")
    coords=[v for x,y in points for v in (X(x),Y(y))]
    if len(points)==1:
        d.add(Rect(coords[0]-1,coords[1]-1,2,2,fillColor=color,strokeColor=color))
    else:d.add(PolyLine(coords,strokeColor=color,strokeWidth=.8))
    return d

def export_pdf(rows,mode,filters):
    stream=BytesIO();styles=getSampleStyleSheet()
    body=ParagraphStyle("Report body",parent=styles["BodyText"],fontName="Helvetica",fontSize=10,leading=14,textColor=colors.HexColor("#"+NAVY))
    small=ParagraphStyle("Report small",parent=body,fontSize=9,leading=12,textColor=colors.HexColor("#"+MUTED))
    heading=ParagraphStyle("Report section",parent=body,fontName="Helvetica-Bold",fontSize=11,leading=15,textColor=colors.white)
    label_style=ParagraphStyle("Report label",parent=body,fontName="Helvetica-Bold",fontSize=9,textColor=colors.HexColor("#"+MUTED))
    pagesize=A4 if mode=="reports" else landscape(A4)
    width=pagesize[0]-76
    demo=bool(filters.get("demo_data"))
    doc=SimpleDocTemplate(stream,pagesize=pagesize,leftMargin=32,rightMargin=32,topMargin=107,bottomMargin=38,title=TITLES[mode],author="SML Mahindra")
    story=[]
    def para(v,style=body):return Paragraph(escape(shown(v)),style)
    def section(title):
        t=Table([[para(title,heading)]],colWidths=[width],hAlign="LEFT")
        t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#"+NAVY)),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7),("LEFTPADDING",(0,0),(-1,-1),10)]))
        story.extend([t,Spacer(1,5)])
    def table(head,data,widths=None):
        widths=widths or [width/len(head)]*len(head)
        t=Table([[para(v,heading) for v in head]]+[[para(v) for v in r] for r in data],colWidths=widths,repeatRows=1,hAlign="LEFT")
        cmds=[("BACKGROUND",(0,0),(-1,0),colors.HexColor("#"+NAVY)),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#"+LIGHT)]),("LINEBELOW",(0,0),(-1,-1),.4,colors.HexColor("#"+LINE)),("LEFTPADDING",(0,0),(-1,-1),9),("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)]
        for ri,row in enumerate(data,1):
            for ci,v in enumerate(row):
                if v in ("OK","NOT OK","Incomplete","Not available","Not tested"):
                    bg,fg=status_style(v);cmds.append(("BACKGROUND",(ci,ri),(ci,ri),colors.HexColor("#"+bg)))
                    t._cellvalues[ri][ci]=para(v,ParagraphStyle("Status",parent=body,fontName="Helvetica-Bold",textColor=colors.HexColor("#"+fg)))
        t.setStyle(TableStyle(cmds));story.extend([t,Spacer(1,12)])
    def inspection(r):
        section("GENERAL TEST INFORMATION")
        rows_general=[]
        pairs=[(("Serial number","serial"),("Model","model")),
               (("Test start (IST)","started"),("Test end (IST)","ended")),
               (("Shift","shift"),("Operator name","operator")),
               (("Duration (s)","cycle_seconds"),("Model variant","variant"))]
        for pair in pairs:
            line=[]
            for item in pair:
                if item is None:line.extend(["",""]);continue
                label,k=item;line.extend([para(label,label_style),para(value_for(k,r.get(k)))])
            rows_general.append(line)
        g=Table(rows_general,colWidths=[width*.20,width*.30,width*.20,width*.30],hAlign="LEFT")
        g.setStyle(TableStyle([("BACKGROUND",(0,0),(0,-1),colors.HexColor("#"+LIGHT)),("BACKGROUND",(2,0),(2,-1),colors.HexColor("#"+LIGHT)),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("GRID",(0,0),(-1,-1),.4,colors.HexColor("#"+LINE)),("TOPPADDING",(0,0),(-1,-1),10),("BOTTOMPADDING",(0,0),(-1,-1),10),("LEFTPADDING",(0,0),(-1,-1),8)]))
        story.extend([g,Spacer(1,20)])
        section("BEARING PRESS INSPECTION RESULTS")
        table(["Parameter","LH","RH"],[["Press position (mm)",r["lh_press_position"],r["rh_press_position"]],["Load (N)",r["lh_press_load"],r["rh_press_load"]],["Result",r["lh_result"],r["rh_result"]]],[width*.44,width*.28,width*.28])
        bg,fg=status_style(r.get("overall_result"))
        large=ParagraphStyle("Overall",parent=body,fontName="Helvetica-Bold",fontSize=19,leading=23,textColor=colors.HexColor("#"+fg),alignment=TA_CENTER)
        overall=Table([[para("OVERALL TEST RESULT",label_style),para(r.get("overall_result"),large)]],colWidths=[width*.52,width*.48],hAlign="LEFT")
        overall.setStyle(TableStyle([("BACKGROUND",(0,0),(0,0),colors.HexColor("#"+LIGHT)),("BACKGROUND",(1,0),(1,0),colors.HexColor("#"+bg)),("BOX",(0,0),(-1,-1),.6,colors.HexColor("#"+LINE)),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("TOPPADDING",(0,0),(-1,-1),13),("BOTTOMPADDING",(0,0),(-1,-1),13),("LEFTPADDING",(0,0),(-1,-1),10)]))
        if "servo_curves" in r:
            story.append(PageBreak());section("DISTANCE VS LOAD"+(" — SYNTHETIC DEMO" if demo else ""))
            for side,curve in r["servo_curves"].items():
                if curve["points"]:story.append(servo_curve_drawing(side,curve["points"],width))
                else:story.append(para(side.upper()+" Servo Press: "+curve["status"],small))
                story.append(Spacer(1,12))
        story.extend([Spacer(1,8),overall,Spacer(1,14),para(r.get("status_detail","Recorded test result")+". All times are shown in IST.",small)])
    if mode in ("summary","spc"):
        s=summary(rows,{k:v for k,v in filters.items() if k!='demo_data'});c=s["counts"]
        selection=", ".join(f"{k.replace('_',' ').title()}: {v}" for k,v in filters.items() if k!="demo_data") or "All matching tests"
        story.extend([para(selection,small),Spacer(1,10)])
    if mode=="summary":
        section("PRODUCTION PERFORMANCE")
        table(["Total","OK","NOT OK","Unknown","Incomplete","Not tested","Pass %"],[[c[k] for k in ("total","ok","nok","unknown","incomplete","not_tested","pass_rate")]])
        if filters.get("presentation")!="table":story.append(production_chart(s["groups"]))
        if filters.get("presentation")!="graph":
            section("GROUPED PRODUCTION RESULTS")
            table(["Group","Total","OK","NOT OK","Unknown","Incomplete","Not tested","Pass %"],[[g[k] for k in ("label","total","ok","nok","unknown","incomplete","not_tested","pass_rate")] for g in s["groups"]])
        section("ADDITIONAL STATISTICS")
        table(["Repeated serials","Min duration (s)","Average duration (s)","Max duration (s)"],[[s["repeated_serials"],s["cycle_seconds"]["min"],s["cycle_seconds"]["mean"],s["cycle_seconds"]["max"]]])
        if s["quality_trend"]:
            a=s["quality_trend"];failed=a["outcome"]=="nok";label="Failure" if failed else "Pass"
            story.append(PageBreak());section(label.upper()+" TREND");story.append(para(a["note"],small))
            if filters.get("presentation")!="table":
                color=colors.HexColor("#C2413A" if failed else "#21875D")
                for key,title,rate in ((a["outcome"],label+" count",False),("failure_rate" if failed else "pass_rate",label+" rate (%)",True)):
                    d=Drawing(700,150);gs=a["groups"];mx=100 if rate else max([1]+[g[key] for g in gs])
                    w=610/max(1,len(gs));x=lambda i:58+(i+.5)*w;y=lambda v:24+105*v/mx
                    for i in range(5):
                        v=mx*i/4;d.add(Line(58,y(v),668,y(v),strokeColor=colors.HexColor("#CED9E2")));d.add(String(15,y(v)-3,f"{v:g}",fontSize=8))
                    segment=[]
                    for i,g in enumerate(gs):
                        v=g[key]
                        if v is None:
                            if len(segment)>1:d.add(PolyLine(segment,strokeColor=color))
                            segment=[];continue
                        if not rate:d.add(Rect(x(i)-w*.35,24,w*.7,105*v/mx,fillColor=color,strokeColor=None))
                        else:
                            segment.append((x(i),y(v)));d.add(Rect(x(i)-2,y(v)-2,4,4,fillColor=color,strokeColor=None))
                    if len(segment)>1:d.add(PolyLine(segment,strokeColor=color))
                    d.add(String(58,138,title,fontSize=11))
                    for i,g in enumerate(gs):
                        if i%max(1,math.ceil(len(gs)/8))==0 or i==len(gs)-1:d.add(String(x(i),10,g["label"][-5:],fontSize=7,textAnchor="middle"))
                    story.append(d)
            if filters.get("presentation")!="graph":
                table(["Time (IST)","Total","OK","NOT OK","Unknown","Incomplete","Not tested","Pass %","Failure %"],[[g[k] for k in ("label","total","ok","nok","unknown","incomplete","not_tested","pass_rate","failure_rate")] for g in a["groups"]])
        if s["failure"]:
            a=s["failure"];story.append(PageBreak());section("FAILURE ANALYSIS")
            story.append(para(a["note"],small))
            table(["Overall NOT OK","Parameter failures","Recorded-limit violations","Cause not recorded"],[[a["overall_nok"],sum(m["confirmed"] for m in a["parameters"]),sum(m["outside"] for m in a["parameters"]),len(a["unidentified"])]])
            if filters.get("presentation")!="graph":
                table(["Parameter","Measurements","Assessed","NOT OK","Outside recorded limits"],[[m[k] for k in ("label","recorded","assessed","confirmed","outside")] for m in a["parameters"]])
            if filters.get("presentation")!="table":
                story.append(failure_daily_plot(a))
                for m in a["parameters"]:
                    section(m["label"].upper()+" - FINAL MEASUREMENT TREND");story.append(failure_plot(m))
            if filters.get("presentation")!="graph":
                section("RECORDED PARAMETER FAILURE EVIDENCE")
                table(["Serial","Start (IST)","Parameter","Actual","Unit","Lower","Upper","Recorded result","Limit result","Evidence"],[[r["serial"],date_label(r["started"]),r["parameter"],r["value"],r["unit"],r["lower"],r["upper"],r["feedback"],r["limit_result"],r["evidence_note"]] for r in a["events"]])
                if a["unidentified"]:
                    section("OVERALL NOT OK - PARAMETER CAUSE NOT RECORDED")
                    table(["Serial","Start (IST)","Shift","Failed side","Reason"],[[r["serial"],date_label(r["started"]),r["shift"],r["side"],r["reason"]] for r in a["unidentified"]])
        if filters.get("presentation")!="graph" and rows:
            # Separate A4 landscape tables with matching record numbers.
            story.append(PageBreak())
            section("DETAILED TEST RECORDS - GENERAL INFORMATION")
            general_keys=tuple(k for k,_ in GENERAL)
            table(["No.","Serial","Model","Variant","Start (IST)","End (IST)","Shift","Operator","Repeat","Duration (s)"],
                  [[i,*[value_for(k,r.get(k)) for k in general_keys]] for i,r in enumerate(rows,1)],
                  [width*x for x in (.04,.115,.095,.10,.13,.13,.055,.12,.065,.15)])
            story.append(PageBreak())
            section("DETAILED TEST RECORDS - BEARING PRESS RESULTS")
            table(["No.","Serial","Repeat","LH position (mm)","RH position (mm)","LH load (N)","RH load (N)","LH result","RH result","Overall"],
                  [[i,r.get("serial"),r.get("repeat_no"),r.get("lh_press_position"),r.get("rh_press_position"),r.get("lh_press_load"),r.get("rh_press_load"),r.get("lh_result"),r.get("rh_result"),r.get("overall_result")] for i,r in enumerate(rows,1)],
                  [width*x for x in (.045,.115,.065,.115,.115,.115,.115,.09,.09,.135)])
    elif mode=="spc":
        for m in s["measurements"].values():
            section(m["label"].upper()+" ("+m["unit"]+")")
            if filters.get("presentation")!="graph":table(["N","Min","Mean","Max","LCL","UCL","LSL","USL","Cp","Cpk"],[[m[k] for k in ("n","min","mean","max","lcl","ucl","lsl","usl","cp","cpk")]])
            if filters.get("presentation")!="table":story.append(pdf_chart(m))
        story.append(para("Preliminary Individuals chart; control limits estimated from moving ranges. Capability indices require a stable homogeneous process and valid specification limits.",small))
    elif rows:
        for i,r in enumerate(rows):
            if i:story.append(PageBreak())
            inspection(r)
    if not rows:story.append(para("No matching tests"))
    def page(c,d):
        w,h=pagesize;c.saveState()
        if LOGO.is_file():
            logo=ImageReader(str(LOGO));iw,ih=logo.getSize();scale=min(108/iw,44/ih)
            c.drawImage(logo,32,h-25-ih*scale,width=iw*scale,height=ih*scale,mask="auto")
        else:
            c.setFillColor(colors.HexColor("#"+NAVY));c.setFont("Helvetica-Bold",12);c.drawString(32,h-40,"SML Mahindra")
        c.setFillColor(colors.HexColor("#"+NAVY));c.setFont("Helvetica-Bold",19 if mode=="reports" else 21);c.drawCentredString((w+104)/2,h-37,TITLES[mode])
        c.setFont("Helvetica",10);c.setFillColor(colors.HexColor("#"+MUTED));c.drawCentredString((w+104)/2,h-53,"Bearing Press Test Rig | Inspection & Quality Records")
        c.setStrokeColor(colors.HexColor("#"+LINE));c.line(32,h-69,w-32,h-69)
        if demo:
            c.setFillColor(colors.HexColor("#FFF2D6"));c.rect(32,h-94,w-64,18,fill=1,stroke=0)
            c.setFillColor(colors.HexColor("#805509"));c.setFont("Helvetica-Bold",9);c.drawCentredString(w/2,h-88,"DEMO DATA - SYNTHETIC / NOT FOR PRODUCTION")
        c.setStrokeColor(colors.HexColor("#"+LINE));c.line(32,30,w-32,30)
        c.setFillColor(colors.HexColor("#"+MUTED));c.setFont("Helvetica",8);c.drawString(32,17,"SML Mahindra | Bearing Press Test Rig");c.drawRightString(w-32,17,"Page "+str(d.page));c.restoreState()
    doc.build(story,onFirstPage=page,onLaterPages=page);return stream.getvalue()
