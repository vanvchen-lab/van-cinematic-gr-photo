"""Contract tests for interruption-safe per-suite evidence."""
if not __debug__:
    raise SystemExit("optimized Python disables assertions")
from pathlib import Path
from tempfile import TemporaryDirectory
from run_tests import Evidence

with TemporaryDirectory() as tmp:
    folder=Path(tmp)/'run'
    ev=Evidence(folder,'data-a',False)
    assert ev.read('audit') is None
    ev.log('audit').write_text('hello',encoding='utf-8')
    ev.save('audit',0)
    ev=Evidence(folder,'data-a',True)
    assert ev.read('audit')=='hello'
    ev.log('audit').write_text('altered',encoding='utf-8')
    assert ev.read('audit') is None
    ev.save('audit',1)
    assert ev.read('audit') is None
    try:
        Evidence(folder,'data-b',True)
    except ValueError:
        pass
    else:
        raise AssertionError("stale evidence accepted")
print("evidence PASS")

from unittest.mock import patch
from run_tests import main
from contextlib import redirect_stdout
from io import StringIO
with TemporaryDirectory() as tmp, patch('run_tests.identity',return_value='release'), patch('run_tests.subprocess.run') as runner:
    names=[]
    def completed(*args,**kwargs):
        log=kwargs['stdout']
        names.append(Path(log.name).stem)
        if names[-1]=='audit':
            log.write('REAL_BATCH PASS ran=24 missing=0\n')
        from subprocess import CompletedProcess
        return CompletedProcess(args,0)
    runner.side_effect=completed
    with patch('sys.argv',['test','--level','release','--batch',tmp,'--fixtures',tmp,
                          '--venv-python','python','--evidence',tmp+'/logs']):
        # This uses a simulated batch. Do not leak synthetic PASS records
        # into the operator's real acceptance stream.
        stream = StringIO()
        with redirect_stdout(stream):
            assert main()==0
        assert "REAL_BATCH PASS ran=24 missing=0" in stream.getvalue()
    assert len(names)==len(set(names))
print('unique release evidence PASS (simulation only, no real photographs)')

from run_tests import active_snapshots
import json
with TemporaryDirectory() as tmp:
    base=Path(tmp)
    for f in (base/'luts',base/'luts/rich'):
        snap=f/'.generation-current'
        snap.mkdir(parents=True)
        (snap/'a.cube').write_text('active')
        (f/'manifest.json').write_text(json.dumps({'generation':snap.name,'files':{'a.cube':''}}))
        (snap/'manifest.json').write_text('copy')
        (f/'.generation-archive').mkdir()
    assert len(list(active_snapshots(base)))==4
print('live LUT evidence PASS')

from accept_formats import RowCache
with TemporaryDirectory() as tmp:
    cache=RowCache(Path(tmp),'first')
    row=['a.jpg','main','xpan','street','street','positive','street',0.25]
    cache.save(row)
    assert cache.load(row[:3])==row
    assert cache.load(['a.jpg','main','portrait20']) is None
    assert RowCache(Path(tmp),'second').load(row[:3]) is None
    cache.path(row[:3]).write_text('broken')
    assert cache.load(row[:3]) is None
    cache.save(row)
    assert cache.load(row[:3])==row
print("format checkpoint PASS")


# A production evidence directory with a 64-character signature and a full
# row digest exceeds legacy MAX_PATH even under a normal project directory.
with TemporaryDirectory() as tmp:
    checkpoint = Path(tmp) / ("长路径-" + "r" * max(4, 135 - len(tmp)))
    signature = "a" * 64
    cache = RowCache(checkpoint, signature)
    row = ["long-name.jpg", "main", "xpan", "street", "street", "positive", "street", 0.25]
    target = cache.path(row[:3])
    assert len(str(checkpoint / signature / target.name)) >= 260
    assert len(target.stem) == 64 and target.parent.name == signature
    try:
        cache.save(row)
        assert RowCache(checkpoint, signature).load(row[:3]) == row
        row[-1] = 0.5
        cache.save(row)
        assert cache.load(row[:3]) == row
        assert list(cache.folder.iterdir()) == [target]
        target.write_text("broken", encoding="utf-8")
        assert cache.load(row[:3]) is None
    finally:
        target.unlink(missing_ok=True)
        cache.folder.rmdir()
print("long Unicode checkpoint, atomic replacement and readback PASS")

# Evidence identity must hash source, active runtimes' package versions and
# model/font assets, not the entire vendored tree of any Python environment.
# This is a local filesystem simulation; no runtime packages are imported.
from types import SimpleNamespace
import run_tests
import os
with TemporaryDirectory() as tmp:
    base=Path(tmp); script=base/'scripts/run_tests.py';script.parent.mkdir();script.write_text('# source')
    current=base/'custom-runtime'; old=base/'old-env'; alternate=base/'.venv-private'
    plain=base/'plain-source'; named=plain/'.venv-private'; sample=plain/'env-example'
    def write(p,text):
        p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8');return p
    # Current runtime is identified by the actual interpreter prefix even
    # when its non-standard environment manager did not leave pyvenv.cfg.
    exe=write(current/'bin/python','synthetic interpreter')
    cur_package=write(current/'lib/python3.12/site-packages/third_party.py','runtime library')
    write(old/'pyvenv.cfg','home = /old/python\nversion = 3.12.3\n')
    write(old/'bin/python','old interpreter')
    old_package=write(old/'lib/python3.12/site-packages/old.json','old library')
    write(alternate/'pyvenv.cfg','home = C:/old/python\n')
    write(alternate/'Scripts/python.exe','old Windows runtime')
    private_package=write(alternate/'Lib/site-packages/third_party.py','old Windows library')
    ordinary=write(plain/'src.py','real source')
    named_source=write(named/'design.json','ordinary folder name, no env evidence')
    write(sample/'pyvenv.cfg','an example cfg, not a real environment')
    sample_source=write(sample/'bin/demo.py','ordinary fixture source')
    model=write(current/'models/face.task','real model bytes')
    font=write(current/'fonts/host.ttf','real font bytes')
    native=write(current/'usr/lib/x86_64-linux-gnu/libEGL.so.1','local native library')
    native_override=write(current/'custom-native/libglib-2.0.so.0','explicit native library')
    external=write(base/'outside-assets/custom.onnx','external model')
    # Assert pruning without recursing through env directories merely to
    # filter their files. Inactive snapshots also stay out of the source walk.
    for folder in (base/'luts',base/'luts/rich'):
        snapshot=folder/'.generation-current'
        write(folder/'manifest.json',json.dumps({'generation':snapshot.name,'files':{'a.cube':''}}))
        write(snapshot/'manifest.json','snapshot');write(snapshot/'a.cube','active cube')
        history=write(folder/'.generation-inactive'/'old.cube','historical')
    live=base/'luts/.generation-current/a.cube'
    opts=SimpleNamespace(level='quick',venv_python=exe,batch=None,fixtures=None,strict_batch=False)
    probe={'prefix':str(current),'base':str(base/'system-python'),'version':'3.12.3','packages':[['example-package','1.0']]}
    names=set(run_tests.source_inputs(base,{current}))
    assert not {cur_package,old_package,private_package,live,history,native,native_override}&names
    assert {ordinary,named_source,sample_source,script}<=names
    with patch('run_tests.__file__',str(script)),patch('run_tests.sys.executable',str(exe)),patch.dict(os.environ,{'VAN_MODEL_DIR':str(external.parent)},clear=True),patch('run_tests.subprocess.check_output',side_effect=lambda *a,**k:json.dumps(probe).encode()) as call:
        before=run_tests.identity(opts)
        for ignored in (cur_package,old_package,private_package,history):
            ignored.write_text('changed ignored runtime/history');assert run_tests.identity(opts)==before,ignored
        for meaningful in (ordinary,named_source,sample_source,model,font,native,external,live):
            old_bytes=meaningful.read_bytes();meaningful.write_bytes(old_bytes+b'+changed')
            assert run_tests.identity(opts)!=before,meaningful
            meaningful.write_bytes(old_bytes);assert run_tests.identity(opts)==before,meaningful
        # Preserve explicit native override identity, not merely source
        # discovery (this fixture is intentionally inside the pruned env).
        with patch.dict(os.environ,{'VAN_NATIVE_DIR':str(native_override.parent)}):
            with_override=run_tests.identity(opts)
            override_bytes=native_override.read_bytes()
            native_override.write_bytes(override_bytes+b'+changed')
            assert run_tests.identity(opts)!=with_override
            native_override.write_bytes(override_bytes)
            assert run_tests.identity(opts)==with_override
        assert run_tests.identity(opts)==before
        probe['packages'][0][1]='2.0';assert run_tests.identity(opts)!=before
        assert all('--' not in args[0] and '-I' in args[0] and '-B' in args[0] for args,_ in call.call_args_list)
print('evidence source walk prunes actual custom and retired venvs; active runtimes/models/fonts/default and explicit native assets/ordinary sources invalidate PASS')

# Registration coverage only: run neither performance nor other render
# suites from this test. The real suite executes in quick/full normally.
from subprocess import CompletedProcess
for level in ('quick','full'):
    seen=[]
    def ok(command,**kw):
        seen.append(Path(command[2]).stem)
        return CompletedProcess(command,0)
    with patch('run_tests.subprocess.run',side_effect=ok),patch('sys.argv',['runner','--level',level]),redirect_stdout(StringIO()):
        assert main()==0
    assert seen.count('test_performance_contract')==1,(level,seen)
print('performance-contract registered exactly once in quick/full (runner simulation) PASS')
