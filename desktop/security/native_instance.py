"""One native instance per OS user, project and application.

QLockFile is the owner election; QLocalServer is the user-only activation
channel. No secrets are written to the lock file or passed in process args.
"""
import hashlib
import json
import os
import time
from pathlib import Path
from PySide6.QtCore import QLockFile,QTimer
from PySide6.QtNetwork import QLocalServer,QLocalSocket

MAX_MESSAGE=4096

def project_identity(profile_id):
    root=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")))/profile_id
    return os.path.normcase(str(root.resolve()))

def channel_name(identity,kind):
    raw=str(Path.home().resolve())+"\0"+identity+"\0"+kind
    return "dynaspede-"+hashlib.sha256(raw.encode()).hexdigest()[:40]

def request_local(identity,kind,message,timeout=800):
    client=QLocalSocket()
    try:
        payload=json.dumps(message,separators=(",",":")).encode()+b"\n"
        if len(payload)>MAX_MESSAGE:return None
        client.connectToServer(channel_name(identity,kind))
        if client.state()!=QLocalSocket.LocalSocketState.ConnectedState and not client.waitForConnected(timeout):return None
        client.write(payload)
        if client.bytesToWrite() and not client.waitForBytesWritten(timeout):return None
        deadline=time.monotonic()+timeout/1000
        data=bytearray()
        while time.monotonic()<deadline:
            if client.bytesAvailable():data.extend(bytes(client.readAll()))
            if len(data)>MAX_MESSAGE:return None
            if b"\n" in data:
                result=json.loads(data.split(b"\n",1)[0])
                return result if isinstance(result,dict) else None
            if client.state()==QLocalSocket.LocalSocketState.UnconnectedState:return None
            client.waitForReadyRead(max(1,int((deadline-time.monotonic())*1000)))
        return None
    except (ValueError,OSError,RuntimeError):return None
    finally:client.abort()

class InstanceGate:
    def __init__(self,identity,kind,handler):
        self.identity=identity;self.kind=kind;self.handler=handler
        self.name=channel_name(identity,kind)
        directory=Path.home()/".dynaspede-native-instances"
        directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.lock=QLockFile(str(directory/(self.name+".lock")))
        self.lock.setStaleLockTime(0)
        self.server=None;self.clients={};self.owned=False

    def enter(self):
        if not self.lock.tryLock(0):
            # The first process may still be initializing its activation server.
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                answer=request_local(self.identity,self.kind,{"op":"activate"},500)
                if answer and answer.get("ok"):return False
                if self.lock.tryLock(0):break
                time.sleep(.1)
            else:raise RuntimeError("Application already running; activation channel unavailable")
        self.owned=True
        self.server=QLocalServer()
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        # Only the elected owner may remove a stale endpoint.
        QLocalServer.removeServer(self.name)
        if not self.server.listen(self.name):
            error=self.server.errorString();self.close();raise RuntimeError("Activation channel unavailable: "+error)
        self.server.newConnection.connect(self._accept)
        return True

    def _accept(self):
        while self.server.hasPendingConnections():
            peer=self.server.nextPendingConnection()
            self.clients[peer]=bytearray()
            peer.readyRead.connect(lambda p=peer:self._read(p))
            peer.disconnected.connect(lambda p=peer:self._drop(p))
            QTimer.singleShot(3000,lambda p=peer:self._expire(p))
            self._read(peer)

    def _expire(self,peer):
        if peer in self.clients:peer.abort();self._drop(peer)

    def _drop(self,peer):
        if peer in self.clients:
            self.clients.pop(peer,None);peer.deleteLater()

    def _read(self,peer):
        data=self.clients.get(peer)
        if data is None:return
        data.extend(bytes(peer.readAll()))
        if len(data)>MAX_MESSAGE:peer.abort();return
        if b"\n" not in data:return
        try:
            msg=json.loads(data.split(b"\n",1)[0])
            result=self.handler(msg) if isinstance(msg,dict) else {"ok":False}
            payload=json.dumps(result,separators=(",",":")).encode()+b"\n"
            if len(payload)>MAX_MESSAGE:raise ValueError("Oversized response")
        except (ValueError,TypeError,RuntimeError,OSError):payload=b'{"ok":false}\n'
        peer.write(payload);peer.flush();peer.disconnectFromServer()

    def close(self):
        for peer in list(self.clients):
            peer.abort();self._drop(peer)
        if self.server:self.server.close();self.server=None
        if self.owned:self.lock.unlock();self.owned=False

def foreground(window):
    if window is None:return
    if window.isMinimized():window.setWindowState(window.windowState() & ~window.windowState().__class__.WindowMinimized)
    else:window.show()
    window.raise_();window.activateWindow()
    # Windows can refuse focus theft; Qt will still restore/raise the window.
