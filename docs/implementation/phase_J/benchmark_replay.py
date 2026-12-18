from pathlib import Path
import zipfile,tempfile,subprocess,sys,os,json,statistics
with tempfile.TemporaryDirectory(prefix='wf-J-') as tmp:
 roots={}
 for label,stem in [('A','H_final'),('B','H_final')]:
  base=Path(tmp,label)
  roots[label]=base
  with zipfile.ZipFile('wayfarer_phase_'+stem+'_codex_review.zip') as z:
   for name in z.namelist():
    if name.startswith(('app/','evals/','fli/')) or name=='tests/conftest.py': z.extract(name,base)
   if label=='B':
    import shutil
    for src in Path('app').rglob('*.py'):
     (base/src).parent.mkdir(parents=True,exist_ok=True)
     shutil.copyfile(src,base/src)
   source=z.read('tests/regression/benchmark_operations.py').decode()
   if label=='A': first=source
   assert first==source
   test=base/'tests/regression/test_ab.py'
   test.parent.mkdir(exist_ok=True)
   test.write_text(source.split('    agent=FlightAgent()')[0].replace('isolated_database,monkeypatch','monkeypatch')+'    print("ABJSON",json.dumps(samples))\n')
 env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','TEMP','TMP','PATH','WINDIR','USERPROFILE','APPDATA','LOCALAPPDATA')}
 env.update(PYTHONHASHSEED='0',PYTHONUTF8='1',PYTHON_DOTENV_DISABLED='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
 data=[]
 for label in 'ABBABAAB':
  r=subprocess.run([sys.executable,'-m','pytest','-qs','tests/regression/test_ab.py'],cwd=roots[label],env=env,capture_output=True,encoding='utf8')
  if r.returncode: raise RuntimeError(r.stdout[-1300:]+r.stderr[-350:])
  row=json.loads(r.stdout.split('ABJSON ')[1].splitlines()[0])
  data.append([label,row])
  print(label,row['graph']['median'],row['two_requests']['median'])
 if len(data)==8:
  out=Path('docs/implementation/phase_J')
  out.mkdir(exist_ok=True)
  (out/'benchmark.json').write_text(json.dumps(data,indent=2)+'\n')
  for k in row:
   for label in 'AB':
    xs=sorted(x for l,d in data if l==label for x in d[k]['raw'])
    print(k,label,statistics.median(xs),xs[75])
