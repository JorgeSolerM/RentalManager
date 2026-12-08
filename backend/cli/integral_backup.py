"""Backup CLI. Schedule export is disabled; restore only creates a new sandbox."""
import argparse,getpass,json,sys
from pathlib import Path
from xml.sax.saxutils import escape
from backend.services import integral_backup as b
from backend.core.backup_crypto import recover_key

def schedule_xml(profile,config_path,python_path):
 import subprocess,csv,io
 sid=next(csv.reader(io.StringIO(subprocess.check_output(['whoami','/user','/fo','csv','/nh'],text=True))))[1]
 hour=profile['daily_time'];command=escape(str(Path(python_path).resolve()));args=escape('-m backend.cli.integral_backup run --scheduled --config "'+str(Path(config_path).resolve())+'"')
 return f'''<?xml version="1.0" encoding="UTF-16"?><Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"><RegistrationInfo><Description>RentalManager integral backup. Prepared only; requires explicit publication and activation.</Description></RegistrationInfo><Triggers><CalendarTrigger><StartBoundary>2026-12-09T{hour}:00</StartBoundary><Enabled>false</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers><Principals><Principal id="Author"><UserId>{escape(sid)}</UserId><LogonType>Password</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals><Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><StartWhenAvailable>true</StartWhenAvailable><Enabled>false</Enabled><ExecutionTimeLimit>PT2H</ExecutionTimeLimit></Settings><Actions Context="Author"><Exec><Command>{command}</Command><Arguments>{args}</Arguments><WorkingDirectory>{escape(profile['source_root'])}</WorkingDirectory></Exec></Actions></Task>'''

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['initialize','run','verify','restore','schedule-export']);p.add_argument('--config',required=True);p.add_argument('--id');p.add_argument('--name');p.add_argument('--recovery-file');p.add_argument('--output');p.add_argument('--scheduled',action='store_true');args=p.parse_args();profile=b.load(args.config,require_source=args.command not in ('verify','restore'))
 if args.command=='initialize':
  if not args.recovery_file:p.error('--recovery-file required')
  password=getpass.getpass('Frase de recuperación (mínimo 16 caracteres): ')
  if password!=getpass.getpass('Repetir frase: '):p.error('Las frases no coinciden')
  b.initialize(profile,password,args.recovery_file);result={'initialized':True,'schedule_enabled':False}
 elif args.command=='run':result=b.run(profile,manual=not args.scheduled)
 elif args.command=='schedule-export':
  if not args.output:p.error('--output required')
  with Path(args.output).open('x',encoding='utf-16') as f:f.write(schedule_xml(profile,args.config,sys.executable))
  result={'exported':True,'registered':False,'enabled':False}
 else:
  if not args.id:p.error('--id required')
  key=recover_key(args.recovery_file,getpass.getpass('Frase de recuperación: ')) if args.recovery_file else None
  if args.command=='verify':result=b.verify(profile,args.id,key)
  else:
   if not args.name:p.error('--name required (new isolated folder only)')
   result=b.restore(profile,args.id,args.name,key)
 print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
