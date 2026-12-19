"""Standalone virtual PLC desktop workbench."""
import argparse,json,threading,tkinter as tk
from tkinter import ttk,filedialog,messagebox
from pathlib import Path
import os
from desktop.app_icons import icon_path,set_windows_identity
from desktop.profile import load_profile
from desktop.sim_plc import demo_map
from desktop.plc_engineering import import_plc_map
from desktop.tag_editor import validate_map,migrate
from .server import Memory,Server

ROOT=Path(__file__).resolve().parents[1]
GROUPS=("Telegram","DI","DO","AI","AO","Report","PCWrite","Calibration","SystemSetup","Recipe","TripLimits")
EDITABLE={"Telegram","DI","DO","AI","AO","Report"}

class App:
    def __init__(self,root,profile,port,map_path=None):
        self.root=root;self.profile=profile;self.server=None;self.worker=None
        self.memory=Memory(self.read_map(Path(map_path)) if map_path else demo_map(profile))
        self.icon=tk.PhotoImage(file=str(ROOT/"frontend/icons/virtual_plc.png"))
        root.iconphoto(True,self.icon)
        if os.name=="nt":root.iconbitmap(str(icon_path(ROOT,"virtual_plc")))
        root.title("Virtual PLC — SLMP Test Workbench");root.geometry("1190x790");root.minsize(880,620)
        style=ttk.Style(root);style.theme_use("clam")
        style.configure(".",font=("Segoe UI",10));style.configure("TButton",padding=(10,7))
        style.configure("Primary.TButton",background="#176b94",foreground="white")
        style.configure("Treeview",rowheight=30);style.configure("Treeview.Heading",font=("Segoe UI",10,"bold"))
        style.configure("Title.TLabel",font=("Segoe UI",21,"bold"));style.configure("Metric.TLabel",font=("Segoe UI",14,"bold"))
        root.columnconfigure(0,weight=1);root.rowconfigure(3,weight=1)
        top=ttk.Frame(root,padding=(18,14));top.grid(sticky="ew");top.columnconfigure(0,weight=1)
        ttk.Label(top,text="Virtual PLC",style="Title.TLabel").grid(row=0,column=0,sticky="w")
        ttk.Label(top,text="Software-in-the-loop  •  SLMP binary 3E TCP  •  Localhost only").grid(row=1,column=0,sticky="w")
        ttk.Button(top,text="Import PLC map",command=self.load).grid(row=0,column=1,rowspan=2,padx=5)
        self.map_label=tk.StringVar(value=str(map_path or "Demo map · "+profile["id"]))
        ttk.Label(root,textvariable=self.map_label,padding=(18,2)).grid(sticky="ew")
        summary=ttk.Frame(root,padding=(18,8));summary.grid(sticky="ew");summary.columnconfigure(4,weight=1)
        ttk.Label(summary,text="127.0.0.1 :").grid(row=0,column=0,padx=(0,5))
        self.port=tk.StringVar(value=str(port));self.port_edit=ttk.Entry(summary,textvariable=self.port,width=8);self.port_edit.grid(row=0,column=1)
        self.start_button=ttk.Button(summary,text="Start server",style="Primary.TButton",command=self.start);self.start_button.grid(row=0,column=2,padx=6)
        self.stop_button=ttk.Button(summary,text="Stop server",command=self.stop,state="disabled");self.stop_button.grid(row=0,column=3)
        self.connection=tk.StringVar(value="Server stopped");ttk.Label(summary,textvariable=self.connection,style="Metric.TLabel").grid(row=0,column=4,sticky="e")
        self.tabs=ttk.Notebook(root);self.tabs.grid(row=3,column=0,sticky="nsew",padx=18,pady=(0,8))
        self.make_control();self.tables={};self.search={};self.edits={};self.selection={}
        for group in GROUPS:self.make_table(group)
        self.make_trace()
        self.message=tk.StringVar(value="Start the server, then connect the dashboard to the same TCP port.")
        ttk.Label(root,textvariable=self.message,padding=(18,8)).grid(row=4,column=0,sticky="ew")
        root.protocol("WM_DELETE_WINDOW",self.close);self.refresh()
    def read_map(self,path):
        if path.suffix.lower()==".xlsx":return import_plc_map(path.read_bytes())
        return validate_map(migrate(json.loads(path.read_text(encoding="utf-8"))))
    def safe(self,fn):
        try:fn();self.message.set("Applied successfully")
        except Exception as e:self.message.set(str(e));messagebox.showerror("Virtual PLC",str(e),parent=self.root)
    def load(self):
        if self.server:messagebox.showinfo("Stop server","Stop the server before changing the map.");return
        path=filedialog.askopenfilename(filetypes=[("PLC map","*.xlsx *.json"),("Excel workbook","*.xlsx"),("JSON","*.json")])
        if not path:return
        def action():
            self.memory=Memory(self.read_map(Path(path)));self.map_label.set(path)
            for table in self.tables.values():table.delete(*table.get_children())
            self.selection.clear()
        self.safe(action)
    def start(self):
        def action():
            port=int(self.port.get())
            if not 1<=port<=65535:raise ValueError("Port must be 1–65535")
            self.server=Server(port,self.memory);self.memory.online=True
            self.worker=threading.Thread(target=self.server.serve_forever,kwargs={"poll_interval":.1},daemon=True);self.worker.start()
            self.start_button.config(state="disabled");self.stop_button.config(state="normal");self.port_edit.config(state="disabled")
        self.safe(action)
    def stop(self):
        if self.server:
            self.memory.online=False;self.server.shutdown();self.server.server_close();self.server=None
        self.start_button.config(state="normal");self.stop_button.config(state="disabled");self.port_edit.config(state="normal")
    def close(self):
        self.stop();self.root.destroy()
    def panel(self,parent,title,row,col):
        f=ttk.LabelFrame(parent,text=title,padding=14);f.grid(row=row,column=col,sticky="nsew",padx=6,pady=6);return f
    def make_control(self):
        frame=ttk.Frame(self.tabs,padding=12);self.tabs.add(frame,text="Machine control")
        for col in range(2):frame.columnconfigure(col,weight=1)
        self.metrics=tk.StringVar();ttk.Label(frame,textvariable=self.metrics,style="Metric.TLabel",wraplength=900).grid(row=0,column=0,columnspan=2,sticky="ew",pady=10)
        m=self.panel(frame,"Sequence & requests",1,0)
        for i,(label,fn) in enumerate([("Sequence ON",lambda:self.memory.machine(True)),("Sequence OFF",lambda:self.memory.machine(False)),("Barcode request · 1",lambda:self.memory.request(1)),("Timestamp request · 2",lambda:self.memory.request(2)),("Report request · 6",lambda:self.memory.request(6))]):
            ttk.Button(m,text=label,command=lambda fn=fn:self.safe(fn)).grid(row=i//2,column=i%2,sticky="ew",padx=4,pady=5)
        c=self.panel(frame,"Mode, step and popup",1,1)
        self.controls={}
        for i,(name,title,initial) in enumerate([("machine_mode","Mode (0 Auto / 2 Manual / 3 Maint.)","0"),("step","PLC step","2"),("popup_id","Popup ID (0 clears)","105"),("interlock_id","Interlock ID (0 clears)","0")]):
            var=tk.StringVar(value=initial);self.controls[name]=var
            ttk.Label(c,text=title).grid(row=i,column=0,sticky="w",pady=4);ttk.Entry(c,textvariable=var,width=9).grid(row=i,column=1,padx=4)
            ttk.Button(c,text="Set",command=lambda n=name,v=var:self.safe(lambda:self.set_control(n,v.get()))).grid(row=i,column=2)
        fault=self.panel(frame,"Fault injection",2,0)
        self.fault_index=tk.StringVar(value="0");self.fault_id=tk.StringVar(value="205")
        for i,(label,var) in enumerate([("Fault index",self.fault_index),("Fault ID",self.fault_id)]):
            ttk.Label(fault,text=label).grid(row=i,column=0,sticky="w");ttk.Entry(fault,textvariable=var,width=12).grid(row=i,column=1,pady=4)
        ttk.Button(fault,text="Inject fault",command=lambda:self.safe(lambda:self.memory.fault(int(self.fault_index.get()),int(self.fault_id.get())))).grid(row=2,column=0,pady=4)
        ttk.Button(fault,text="Clear selected",command=lambda:self.safe(lambda:self.memory.fault(int(self.fault_index.get()),-1))).grid(row=2,column=1)
        ttk.Button(fault,text="Clear all",command=lambda:self.safe(self.clear_faults)).grid(row=3,column=0,columnspan=2,sticky="ew")
        self.fault_summary=tk.StringVar(value="No active fault");ttk.Label(fault,textvariable=self.fault_summary,wraplength=380).grid(row=4,column=0,columnspan=2,sticky="w",pady=5)
        comm=self.panel(frame,"Communication failure simulation",2,1)
        ttk.Button(comm,text="Disconnect SLMP",command=lambda:self.set_online(False)).grid(row=0,column=0,padx=4,pady=4,sticky="ew")
        ttk.Button(comm,text="Reconnect SLMP",command=lambda:self.set_online(True)).grid(row=0,column=1,padx=4,pady=4,sticky="ew")
        self.delay=tk.StringVar(value="0");ttk.Label(comm,text="Response delay (ms)").grid(row=1,column=0,sticky="w");ttk.Entry(comm,textvariable=self.delay,width=9).grid(row=1,column=1)
        ttk.Button(comm,text="Apply delay",command=lambda:self.safe(self.set_delay)).grid(row=2,column=0,pady=5)
        ttk.Button(comm,text="Fail next read/write",command=lambda:self.safe(self.fail)).grid(row=2,column=1,pady=5)
        ttk.Label(frame,text="All controls modify virtual PLC memory only. No physical PLC access.",wraplength=900).grid(row=3,column=0,columnspan=2,sticky="w",pady=12)
    def set_control(self,name,value):
        value=int(value)
        if name=="machine_mode" and value not in (0,2,3):raise ValueError("Mode must be 0, 2 or 3")
        with self.memory.lock:self.memory._control(name,value)
    def clear_faults(self):
        for i in range(50):self.memory.fault(i,-1)
    def set_online(self,value):
        with self.memory.lock:self.memory.online=value
        self.message.set("SLMP accepting requests" if value else "SLMP requests disconnected; server remains available to reconnect")
    def set_delay(self):
        n=int(self.delay.get())
        if not 0<=n<=10000:raise ValueError("Delay must be 0–10000 ms")
        with self.memory.lock:self.memory.delay_ms=n
    def fail(self):
        with self.memory.lock:self.memory.fail_next+=1
    def make_table(self,group):
        frame=ttk.Frame(self.tabs,padding=12);self.tabs.add(frame,text={"PCWrite":"PC writes","SystemSetup":"Setup","TripLimits":"Trip limits"}.get(group,group));frame.columnconfigure(0,weight=1);frame.rowconfigure(1,weight=1)
        q=tk.StringVar();self.search[group]=q
        tools=ttk.Frame(frame);tools.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,8));ttk.Label(tools,text="Search").pack(side="left");ttk.Entry(tools,textvariable=q,width=35).pack(side="left",padx=8)
        table=ttk.Treeview(frame,columns=("name","address","type","value"),show="headings",selectmode="browse")
        for k,label,width in [("name","Tag name",290),("address","PLC address",110),("type","Data type",95),("value","Live value",280)]:
            table.heading(k,text=label);table.column(k,width=width,minwidth=70,stretch=k in ("name","value"))
        table.grid(row=1,column=0,sticky="nsew");bar=ttk.Scrollbar(frame,orient="vertical",command=table.yview);bar.grid(row=1,column=1,sticky="ns");table.configure(yscrollcommand=bar.set)
        self.tables[group]=table
        editor=ttk.Frame(frame);editor.grid(row=2,column=0,columnspan=2,sticky="ew",pady=10)
        var=tk.StringVar();self.edits[group]=var
        if group in EDITABLE:
            ttk.Label(editor,text="Selected tag value").pack(side="left");ttk.Entry(editor,textvariable=var,width=30).pack(side="left",padx=8)
            ttk.Button(editor,text="Apply value",style="Primary.TButton",command=lambda:self.safe(lambda:self.apply(group))).pack(side="left")
            if group in ("DI","DO"):
                ttk.Button(editor,text="ON",command=lambda:self.set_bool(group,True)).pack(side="left",padx=4);ttk.Button(editor,text="OFF",command=lambda:self.set_bool(group,False)).pack(side="left")
            ttk.Label(frame,text="Select a row, enter a number, true/false, or JSON array, then Apply.",padding=(0,4)).grid(row=3,column=0,sticky="w")
        else:ttk.Label(editor,text="Read-only monitor · values written by the dashboard over SLMP").pack(side="left")
        table.bind("<<TreeviewSelect>>",lambda e:self.select(group))
    def select(self,group):
        selected=self.tables[group].selection()
        if not selected:return
        name=selected[0]
        if self.selection.get(group)==name:return
        self.selection[group]=name
        with self.memory.lock:self.edits[group].set(json.dumps(self.memory.value(self.memory.fields[group,name])))
    def apply(self,group):
        name=self.selection.get(group)
        if not name or name not in self.tables[group].selection():raise ValueError("Select a tag first")
        self.memory.edit(group,name,json.loads(self.edits[group].get()))
    def set_bool(self,group,value):
        self.edits[group].set(json.dumps(value));self.safe(lambda:self.apply(group))
    def make_trace(self):
        frame=ttk.Frame(self.tabs,padding=12);self.tabs.add(frame,text="Traffic")
        frame.columnconfigure(0,weight=1);frame.rowconfigure(1,weight=1)
        self.traffic=tk.StringVar();ttk.Label(frame,textvariable=self.traffic,style="Metric.TLabel").grid(row=0,column=0,sticky="w",pady=10)
        self.trace=tk.Listbox(frame,font=("Consolas",11));self.trace.grid(row=1,column=0,sticky="nsew")
        sb=ttk.Scrollbar(frame,command=self.trace.yview);sb.grid(row=1,column=1,sticky="ns");self.trace.configure(yscrollcommand=sb.set);self.last_trace=()
    def refresh(self):
        try:
            self.memory.tick()
            with self.memory.lock:
                self.connection.set("Server stopped" if not self.server else "ONLINE • SLMP" if self.memory.online else "DISCONNECTED")
                self.metrics.set("Sequence: "+("ON" if self.memory.control("sequence_on") else "OFF")+"   |   Step: "+str(self.memory.control("step"))+"   |   PC request: "+str(self.memory.control("pc_command"))+"   |   ACK: "+str(self.memory.control("pc_ack")))
                active=[f"{i}: {v}" for i,v in enumerate(self.memory.read("D",1500,50)) if v!=65535]
                self.fault_summary.set("Active faults: "+", ".join(active) if active else "No active fault")
                self.traffic.set(f"Reads: {self.memory.reads:,}     Writes: {self.memory.writes:,}     Injected errors: {self.memory.errors:,}")
                trace=tuple(self.memory.trace);values=self.memory.snapshot()
            if trace!=self.last_trace:self.trace.delete(0,"end");self.trace.insert("end",*trace);self.last_trace=trace
            for group,table in self.tables.items():
                q=self.search[group].get().casefold();visible={}
                for g,n,a,t,v in values:
                    if g==group and q in (n+" "+a).casefold():visible[n]=(n,a,t,json.dumps(v))
                for iid in table.get_children():
                    if iid not in visible:table.delete(iid)
                for n,row in visible.items():
                    if table.exists(n):
                        if tuple(map(str,table.item(n,"values")))!=tuple(map(str,row)):table.item(n,values=row)
                    else:table.insert("","end",iid=n,values=row)
        except Exception as e:self.message.set("Refresh: "+str(e))
        self.root.after(100,self.refresh)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=5000);parser.add_argument("--map");parser.add_argument("--profile",default=None)
    args=parser.parse_args()
    set_windows_identity("virtual_plc")
    root=tk.Tk();App(root,load_profile(ROOT,args.profile),args.port,args.map);root.mainloop()

if __name__=="__main__":main()
