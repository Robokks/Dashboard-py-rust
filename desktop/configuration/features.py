"""Project-scoped optional feature policy; shared by all report hosts."""
import json
from uuid import uuid4

def read(folder):
    path=folder/"features.json"
    if not path.exists():return {"nlp_enabled":True}
    return validate(json.loads(path.read_text(encoding="utf8")))

def validate(value):
    if not isinstance(value,dict) or set(value)!={"nlp_enabled"} or type(value["nlp_enabled"]) is not bool:
        raise ValueError("Expected nlp_enabled boolean")
    return dict(value)

def save(folder,value):
    value=validate(value);path=folder/"features.json"
    temp=folder/("."+uuid4().hex+".tmp")
    try:
        temp.write_text(json.dumps(value,indent=2),encoding="utf8");temp.replace(path)
    finally:temp.unlink(missing_ok=True)
    return value
