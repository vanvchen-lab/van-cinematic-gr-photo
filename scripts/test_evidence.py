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
