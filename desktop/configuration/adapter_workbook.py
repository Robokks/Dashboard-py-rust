"""Import adapter names in exact Excel row order; no PLC access."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
from .model_catalog import MAX_ADAPTERS, normalize_adapter_names

LIMIT=4*1024*1024

def import_xlsx(data):
    if len(data)>LIMIT:raise ValueError("Workbook exceeds 4 MB")
    with ZipFile(BytesIO(data)) as archive:
        if len(archive.infolist())>100 or sum(i.file_size for i in archive.infolist())>32*1024*1024:
            raise ValueError("Workbook expansion limit exceeded")
    book=load_workbook(BytesIO(data),read_only=True,data_only=False,keep_links=False)
    try:
        if len(book.sheetnames)!=1:raise ValueError("Use one worksheet with Adapter Name in A1")
        ws=book.active
        if not ws.max_row or ws.max_row>MAX_ADAPTERS+1 or ws.max_column!=1:
            raise ValueError("Use one column with up to 960 adapter names")
        rows=iter(ws.iter_rows())
        head=next(rows)[0].value
        if not isinstance(head,str) or head.strip().casefold() not in ("adapter name","adaptor name"):
            raise ValueError("Expected Adapter Name in A1")
        names=[]
        for (cell,) in rows:
            if cell.data_type=="f" or cell.value is None:
                raise ValueError("Blank rows and formulas are not allowed in the adapter list")
            names.append(cell.value)
        return normalize_adapter_names(names)
    finally:book.close()

def template(names=()):
    book=Workbook();ws=book.active;ws.title="Adapters";ws.append(["Adapter Name"])
    for name in names:
        ws.append([name]);ws.cell(ws.max_row,1).data_type="s"
    ws.column_dimensions["A"].width=42;ws.freeze_panes="A2"
    out=BytesIO();book.save(out);book.close();return out.getvalue()

def save_template(folder, names=()):
    """Save an export without a native file dialog or overwriting any existing file."""
    content=template(names)
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    for number in range(1,10001):
        name="Adapter_Master.xlsx" if number==1 else f"Adapter_Master_{number}.xlsx"
        path=folder/name
        try:stream=path.open("xb")
        except FileExistsError:continue
        try:
            with stream:
                stream.write(content)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return path.resolve()
    raise OSError("Too many adapter exports in the folder")
