"""Adapter to the shared recording library; durable regular-log batches."""
from datetime import datetime, timezone
import math
from ..logger_shared.core import Channel, Sample, Quality
from ..logger_shared.recorder import SQLiteRecorder

UNITS={"speed":"rpm","torque":"Nm","pressure":"bar","temperature":"°C","power":"kW"}

class RecordingJournal:
    """One owner thread per journal. Sequence increments only after commit."""
    def __init__(self,path,channels,metadata):
        self.channels=tuple(channels)
        self.recorder=SQLiteRecorder(path,[Channel(k,k,UNITS.get(k,""),"float","dashboard") for k in channels],metadata)
        self.sequence=0
        self.recorder.start()

    def append(self,rows):
        samples=[]
        for seq,row in enumerate(rows,self.sequence+1):
            moment=datetime.fromtimestamp(row[0],timezone.utc)
            samples.extend(Sample(k,float(v) if math.isfinite(v) else None,moment,seq,Quality.GOOD if math.isfinite(v) else Quality.INVALID) for k,v in zip(self.channels,row[1:]))
        self.recorder.append(samples)
        self.sequence+=len(rows)

    def close(self):
        self.recorder.stop()
