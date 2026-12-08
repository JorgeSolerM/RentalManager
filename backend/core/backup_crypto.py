"""Private backup keys: Windows DPAPI plus portable password-protected recovery."""
import os,ctypes,subprocess,csv,io,struct
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
MAGIC=b'RMBACK01';CHUNK=1024*1024

def private_directory(path):
 path=Path(path);path.mkdir(parents=True,exist_ok=True)
 if path.is_symlink() or path.is_junction():raise ValueError('unsafe_private_directory')
 if os.name=='nt':
  row=next(csv.reader(io.StringIO(subprocess.check_output(['whoami','/user','/fo','csv','/nh'],text=True))))
  subprocess.run(['icacls',str(path),'/inheritance:r','/grant:r','*'+row[1]+':(OI)(CI)F','*S-1-5-18:(OI)(CI)F','*S-1-5-32-544:(OI)(CI)F'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 else:path.chmod(0o700)
 return path

def dpapi(raw,encrypt):
 if os.name!='nt':raise RuntimeError('Windows DPAPI required for unattended key storage')
 class Blob(ctypes.Structure):_fields_=[('size',ctypes.c_ulong),('data',ctypes.POINTER(ctypes.c_ubyte))]
 buffer=ctypes.create_string_buffer(raw);source=Blob(len(raw),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)));target=Blob()
 if encrypt:ok=ctypes.windll.crypt32.CryptProtectData(ctypes.byref(source),ctypes.c_wchar_p('RentalManager backup'),None,None,None,1,ctypes.byref(target))
 else:ok=ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target))
 if not ok:raise OSError('key_unavailable_for_this_windows_account')
 try:return ctypes.string_at(target.data,target.size)
 finally:ctypes.windll.kernel32.LocalFree(target.data)

def recovery_key(password,salt):
 if len(password)<16:raise ValueError('Use at least 16 characters for the recovery passphrase')
 return Scrypt(salt=salt,length=32,n=2**17,r=8,p=1).derive(password.encode('utf-8'))

def create_key(state,password,recovery_file):
 state=private_directory(state);key_path=state/'key.dpapi';recovery_file=Path(recovery_file)
 if key_path.exists() or recovery_file.exists():raise ValueError('key_or_recovery_already_exists')
 master=os.urandom(32);salt=os.urandom(16);nonce=os.urandom(12)
 payload=b'RMKEY001'+salt+nonce+AESGCM(recovery_key(password,salt)).encrypt(nonce,master,b'RMKEY001')
 protected=dpapi(master,True)
 with recovery_file.open('xb') as f:f.write(payload)
 with key_path.open('xb') as f:f.write(protected)
 return master

def load_key(state):
 p=Path(state)/'key.dpapi'
 if p.is_symlink() or not p.is_file():raise ValueError('key_not_configured')
 raw=dpapi(p.read_bytes(),False)
 if len(raw)!=32:raise ValueError('invalid_key')
 return raw

def recover_key(path,password):
 raw=Path(path).read_bytes()
 if len(raw)!=84 or raw[:8]!=b'RMKEY001':raise ValueError('invalid_recovery_key')
 return AESGCM(recovery_key(password,raw[8:24])).decrypt(raw[24:36],raw[36:],b'RMKEY001')

def encrypt_file(source,destination,key):
 nonce=os.urandom(12);header=MAGIC+nonce;ctx=Cipher(algorithms.AES(key),modes.GCM(nonce)).encryptor();ctx.authenticate_additional_data(header)
 with Path(source).open('rb') as src,Path(destination).open('xb') as dst:
  dst.write(header)
  while chunk:=src.read(CHUNK):dst.write(ctx.update(chunk))
  dst.write(ctx.finalize());dst.write(ctx.tag);dst.flush();os.fsync(dst.fileno())

def decrypt_file(source,destination,key):
 source=Path(source);size=source.stat().st_size
 if size<36:raise ValueError('invalid_archive')
 try:
  with source.open('rb') as src,Path(destination).open('xb') as dst:
   header=src.read(20)
   if header[:8]!=MAGIC:raise ValueError('invalid_archive')
   src.seek(-16,2);tag=src.read(16);src.seek(20);remaining=size-36
   ctx=Cipher(algorithms.AES(key),modes.GCM(header[8:20],tag)).decryptor();ctx.authenticate_additional_data(header)
   while remaining:
    chunk=src.read(min(CHUNK,remaining))
    if not chunk:raise ValueError('truncated_archive')
    remaining-=len(chunk);dst.write(ctx.update(chunk))
   dst.write(ctx.finalize()) # Plaintext is never consumed until authentication succeeds.
 except Exception:
  Path(destination).unlink(missing_ok=True);raise
