"""Offline issuer; keep private PEM and passphrase off customer PCs."""
import argparse,getpass,time,re
from pathlib import Path
from uuid import uuid4
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,BestAvailableEncryption,load_pem_private_key
from .demo_license import signed_key,public_key
def main():
    p=argparse.ArgumentParser(description=__doc__);subs=p.add_subparsers(dest="cmd",required=True)
    init=subs.add_parser("init");init.add_argument("private",type=Path);init.add_argument("public",type=Path)
    issue=subs.add_parser("issue");issue.add_argument("private",type=Path);issue.add_argument("--device",required=True);issue.add_argument("--days",type=int,default=30)
    check=subs.add_parser("validate-public");check.add_argument("public",type=Path);a=p.parse_args()
    if a.cmd=="validate-public":public_key(a.public);print("Ed25519 public key valid");return
    password=getpass.getpass("Issuer private-key passphrase: ").encode()
    if not password:p.error("Passphrase required")
    if a.cmd=="init":
        if len(password)<12 or password!=getpass.getpass("Confirm passphrase: ").encode():p.error("Use matching passphrase of at least 12 characters")
        if a.private.exists() or a.public.exists():p.error("Refusing to overwrite issuer keys")
        key=Ed25519PrivateKey.generate()
        with a.private.open("xb") as out:out.write(key.private_bytes(Encoding.PEM,PrivateFormat.PKCS8,BestAvailableEncryption(password)))
        with a.public.open("xb") as out:out.write(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        print("Issuer key pair created. Keep private key offline.")
    else:
        if not 1<=a.days<=365 or not re.fullmatch(r"[a-f0-9]{32}",a.device):p.error("Invalid device or duration")
        key=load_pem_private_key(a.private.read_bytes(),password=password)
        if not isinstance(key,Ed25519PrivateKey):p.error("Expected Ed25519 private key")
        now=int(time.time())
        print(signed_key(key,{"edition":"demo","device":a.device,"id":uuid4().hex,"issued_at":now,"expires_at":now+a.days*86400}))
if __name__=="__main__":main()
