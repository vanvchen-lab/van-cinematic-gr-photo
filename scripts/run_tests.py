"""Run independent test processes with explicit optional coverage."""

import argparse
import hashlib
import json
import re
import shutil
import os
import subprocess
import sys
from pathlib import Path


def active_snapshots(root):
    """Track actual live cubes and manifests, excluding inactive history."""
    for folder in (root/'luts',root/'luts/rich'):
        manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
        generation=manifest['generation']
        if not re.fullmatch(r'\.generation-[a-zA-Z0-9_-]+',generation):
            raise ValueError('invalid generation name')
        active=folder/generation
        if active.is_symlink() or (hasattr(active, "is_junction") and active.is_junction()):
            raise ValueError('unexpected snapshot link')
        for name in ['manifest.json',*manifest['files']]:
            if Path(name).name!=name or (active/name).is_symlink():
                raise ValueError('invalid snapshot member')
            yield active/name


def seam_tool(venv_python):
    """Use the same executable for the real and synthetic seam checks."""
    override = os.environ.get("VAN_SSIMULACRA2")
    if override:
        return Path(shutil.which(override) or override).absolute()
    name = "ssimulacra2.exe" if os.name == "nt" else "ssimulacra2"
    return Path(venv_python).parent.absolute()/name


def external_assets(options):
    """Account for actual overrides, not just the names of their directories."""
    if os.environ.get("VAN_SSIMULACRA2") or options.level == "release":
        yield seam_tool(options.venv_python)
    for name in ("VAN_MODEL_DIR", "VAN_NATIVE_DIR"):
        if os.environ.get(name):
            yield from (p for p in Path(os.environ[name]).iterdir() if p.is_file() and
                        (p.suffix in (".task", ".tflite", ".onnx") or ".so" in p.name))
    for font in os.environ.get("VAN_CJK_FONT", "").split(os.pathsep):
        if font and Path(font).is_file():
            yield Path(font)


def _venv_directory(path):
    """A PEP-405 marker and environment layout, not just a directory name."""
    if not (path/'pyvenv.cfg').is_file():
        return False
    # Existing or broken executable links also identify an old environment;
    # a plain source folder named .venv-private is not sufficient evidence.
    for rel in ('bin/python','bin/python3','Scripts/python.exe','bin/activate','Scripts/activate.bat'):
        candidate=path/rel
        if candidate.is_file() or candidate.is_symlink():
            return True
    return ((path/'Lib/site-packages').is_dir() or
            any(p.is_dir() for p in (path/'lib').glob('python*/site-packages')))


def source_inputs(root, runtime_roots):
    """Prune environments and inactive generations before enumerating files."""
    runtime_roots={p.resolve() for p in runtime_roots}
    suffixes={'.py','.json','.md','.sha256','.cube','.onnx','.yaml','.txt','.ps1','.sh','.tflite','.task','.otf','.ttf'}
    for parent,dirs,files in os.walk(root,topdown=True,followlinks=False):
        folder=Path(parent)
        dirs[:]=[name for name in dirs if name!='__pycache__' and not name.startswith('.generation-')
                 and (folder/name).resolve() not in runtime_roots and not _venv_directory(folder/name)]
        for name in files:
            path=folder/name
            if path.suffix in suffixes and path.is_file():
                yield path


def _interpreter(exe):
    """Retain venv executable paths (often symlinks), resolving bare PATH names."""
    exe=Path(exe)
    if not exe.is_absolute() and exe.parent==Path('.'):
        found=shutil.which(str(exe))
        if not found:
            raise ValueError('cannot locate interpreter '+str(exe))
        exe=Path(found)
    return exe.absolute()


def identity(options):
    """Invalidate saved results on changes to code, active assets, runtime or fixtures."""
    h=hashlib.sha256()
    root=Path(__file__).resolve().parents[1]
    inputs=[]
    runtime_roots=set()
    # Query the actual requested runtimes once. Package versions remain in
    # the identity; actual isolated prefixes are excluded from source walk.
    # -I ignores accidental user packages and -B avoids bytecode writes.
    interpreters={_interpreter(exe) for exe in (sys.executable,options.venv_python) if exe}
    for exe in sorted(interpreters):
        h.update(str(exe).encode())
        payload=subprocess.check_output([str(exe),"-I","-B","-c",
            "import sys,json,importlib.metadata as m;print(json.dumps(dict(prefix=sys.prefix,base=sys.base_prefix,version=sys.version,packages=sorted((x.name,x.version) for x in m.distributions()))))"])
        h.update(payload)
        runtime=json.loads(payload)
        prefix=Path(runtime['prefix']); base=Path(runtime['base'])
        if prefix.resolve()!=base.resolve():
            runtime_roots.add(prefix)
        for d in ('models','fonts'):
            inputs.extend(p for p in (prefix/d).glob('*') if p.is_file())
        # setup_env.py installs known Linux ELF dependencies here when the
        # system loader cannot provide them. Include these actual local
        # assets even though the isolated runtime is pruned from source walk.
        # Explicit VAN_NATIVE_DIR remains covered by external_assets().
        inputs.extend(p for p in (prefix/'usr/lib/x86_64-linux-gnu').glob('*.so*') if p.is_file())
    inputs.extend(source_inputs(root,runtime_roots))
    inputs.extend(active_snapshots(root))
    inputs.extend(external_assets(options))
    if options.batch:
        inputs.extend(p for p in options.batch.iterdir() if p.is_file() and p.suffix.lower() in ('.jpg','.jpeg','.png','.heic','.heif','.hif'))
    if options.fixtures:
        inputs.extend(p for p in options.fixtures.iterdir() if p.is_file())
    # -I ignores PYTHONPATH, although optional CPU runtimes can be
    # supplied that way. Bind their versions to resumable evidence too.
    if os.environ.get("PYTHONPATH"):
        h.update(os.environ["PYTHONPATH"].encode())
        import importlib.metadata as metadata
        h.update(str(sorted((p.name,p.version) for p in metadata.distributions())).encode())
    for path in sorted(set(inputs)):
        h.update(str(path.absolute()).encode())
        with path.open('rb') as stream:
            h.update(hashlib.file_digest(stream,'sha256').digest())
    h.update(str((options.level,options.strict_batch,str(options.batch),str(options.fixtures))).encode())
    h.update(str(sorted((k,v) for k,v in os.environ.items() if k.startswith('VAN_'))).encode())
    return h.hexdigest()


class Evidence:
    def __init__(self,folder,signature,resume):
        self.folder=folder
        stamp=folder/'inputs.sha256'
        if resume:
            if stamp.read_text(encoding='utf-8')!=signature:
                raise ValueError('test inputs changed, start a new evidence directory')
        else:
            folder.mkdir(parents=True,exist_ok=False)
            stamp.write_text(signature,encoding='utf-8')

    def log(self,name):
        return self.folder/(name+'.log')

    def read(self,name):
        try:
            payload=self.log(name).read_bytes()
            if ((self.folder/(name+'.rc')).read_text(encoding='utf-8')=='0' and
                (self.folder/(name+'.sha256')).read_text(encoding='utf-8')==hashlib.sha256(payload).hexdigest()):
                return payload.decode('utf-8')
        except (OSError,UnicodeError):
            pass
        return None

    def save(self,name,rc):
        value=hashlib.sha256(self.log(name).read_bytes()).hexdigest()
        (self.folder/(name+'.sha256')).write_text(value,encoding='utf-8')
        (self.folder/(name+'.rc')).write_text(str(rc),encoding='utf-8')


def main():
    if not __debug__:
        raise SystemExit("optimized Python disables assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--level",choices=("quick","full","release"),default="full")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--resume",action="store_true",help="resume an unchanged evidence run")
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--venv-python", type=Path)
    parser.add_argument("--strict-batch", action="store_true")
    options = parser.parse_args()
    if options.level=="release":
        if not all((options.batch,options.venv_python,options.fixtures,options.evidence)):
            parser.error("release needs --batch --fixtures --venv-python --evidence (new directory)")
        options.strict_batch=True
    if options.fixtures and not options.venv_python:
        parser.error("fixtures require --venv-python")
    extra = [options.batch] if options.batch else []
    if options.strict_batch:
        if not extra:
            parser.error("--strict-batch requires --batch")
        extra.append("--strict-batch")
    if options.resume and not options.evidence:
        parser.error("--resume needs --evidence")
    evidence=None
    if options.evidence:
        dest=options.evidence
        if dest.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
            parser.error("choose an evidence folder outside the skill")
        try:
            evidence=Evidence(dest,identity(options),options.resume)
        except (ValueError,OSError) as exc:
            parser.error(str(exc))
    base = sys.executable
    venv = options.venv_python
    suites = [
        ("process",base,"test_process",[]),
        ("heif-input",base,"test_heif",[]),
        ("optimization",base,"test_optimization",[]),
        ("performance-contract",base,"test_performance_contract",[]),
        ("recovery", base, "test_recovery", []),
        ("evidence",base,"test_evidence",[]),
        ("roundtrip", base, "test_roundtrip", []),
        ("workflow", base, "test_workflow", []),
        ("contract", base, "test_contract", []),
        ("sync", base, "check_rule_sync", []),
        ("field", base, "test_field", []),
        ("setup", base, "test_setup", []),
        ("stock", base, "test_stock", []),
        ("chromatic-print", base, "test_chromatic_print", []),
        ("stock-identity", base, "test_stock_identity", []),
        ("spatial-resolution", base, "test_spatial_resolution", []),
        ("overlay-portrait", base, "test_overlay_portrait", []),
        ("scene-response", base, "test_scene_response", []),
        ("integrity", base, "test_integrity", []),
        ("protection", base, "test_protection", []),
        ("aesthetics", base, "test_aesthetics", []),
        ("generalization",base,"test_generalization",[]),
        ("emulsion", base, "test_emulsion", []),
        ("optics", base, "test_optics", []),
        ("expansion", base, "test_expansion", []),
        ("inspection", base, "test_inspection", []),
        ("decision", base, "test_decision", []),
        ("drift",base,"test_drift",[]),
        ("direction",base,"test_direction",[]),
        ("check",base,"test_check",[]),
        ("landmarks",base,"test_landmarks",[]),
        ("structure",base,"test_structure",[]),
        ("subjects",base,"test_subjects",[]),
        ("studio",base,"test_studio",[]),
        ("strength",base,"test_strength",[]),
        ("refinement",base,"test_refinement",[]),
        ("matte",base,"test_matte",[]),
        ("trimap",base,"test_trimap",[]),
        ("harmony",base,"test_harmony",[]),
        ("selective", base, "test_selective", []),
        ("finish", base, "test_finish", []),
        ("colour-balance", base, "test_colour_balance", []),
        ("palette", base, "test_palette", []),
        ("print", base, "test_print", []),
        ("rules", base, "test_rules", []),
        ("composition", base, "test_composition", []),
        ("gate", base, "test_gate", []),
        ("brands", base, "test_brands", []),
        ("rendering", base, "test_rendering", []),
        ("ricoh", base, "test_ricoh", []),
        ("gh2", base, "test_gh2", []),
        ("base", base, "test_cinematic_frame", []),
        ("revision", base, "test_revision", []),
        ("fifth", base, "test_fifth", []),
        ("audit", base, "test_audit", extra),
        ("fallback", base, "test_vision", []),
        (
            "models",
            venv if options.fixtures else None,
            "test_vision",
            [options.fixtures],
        ),
        ("colour+registration", venv, "accept_colour", []),
    ]
    if options.level=="quick":
        if options.batch or options.fixtures or options.strict_batch:
            parser.error("quick does not accept batch or fixtures")
        suites=[row for row in suites if row[0] in ("heif-input","process","optimization","performance-contract","field","setup","stock","chromatic-print","stock-identity","spatial-resolution","overlay-portrait","scene-response","integrity","sync","generalization","colour-balance","evidence","roundtrip","contract","workflow","decision","emulsion","expansion","studio","rules","check")]
    if options.level=="release":
        photos=[options.batch/("in-"+k+".jpg") for k in ("ab1","an1","am1","ai1")]
        suites.extend((name+"-real",venv,"accept_"+name,[options.batch]) for name in
                      ("brands","calibration","composition","palette","framing"))
        suites.append(("formats-real",venv,"accept_formats",[options.batch,"--checkpoint",dest/"format-rows"]))
        suites.extend([("finish-real",venv,"accept_finish",[options.batch,dest/"frames"]),
                       ("history",venv,"accept_history",photos),
                       ("repair",venv,"accept_repair",photos),
                       ("seams",venv,"accept_seams",[photos[0],"260","680","--tool",seam_tool(venv)]),
                       ("rich-lut",venv,"accept_colour",["--rich"]),
                       ("rebake",venv,"verify_luts",["--rebake"]),
                       ("models-full",venv,"cinematic_frame",["--self-check","--strict","--full-models"])])
    if len({row[0] for row in suites}) != len(suites):
        parser.error("duplicate suite names would overwrite test evidence")
    summary = {"real batch": "INCOMPLETE" if extra else "SKIP"}
    for name, python, script, args in suites:
        if not python:
            summary[name] = "SKIP"
            continue
        if evidence:
            saved=evidence.read(name) if options.resume else None
            if saved is not None:
                print("Verified saved result",name,flush=True)
                status=subprocess.CompletedProcess([],0,saved if name=="audit" else None)
            else:
                print("Running",name,flush=True)
                if name=="finish-real" and args[1].exists():
                    import uuid
                    args[1]=dest/("frames-"+uuid.uuid4().hex)
                for suffix in (".rc",".sha256",".log"):
                    (dest/(name+suffix)).unlink(missing_ok=True)
                with evidence.log(name).open("x",encoding="utf-8") as log:
                    status=subprocess.run([python,"-B",Path(__file__).with_name(script+".py"),*args],
                                          stdout=log,stderr=subprocess.STDOUT,text=True,encoding="utf-8",
                                          env=dict(os.environ,PYTHONUTF8="1"))
                status.stdout=evidence.log(name).read_text(encoding="utf-8") if name=="audit" else None
                evidence.save(name,status.returncode)
        else:
            status = subprocess.run(
                [python, "-B", Path(__file__).with_name(script + ".py"), *args],
                stdout=subprocess.PIPE if name == "audit" and extra else None, text=True
            )
        summary[name] = "FAIL" if status.returncode else "PASS"
        if status.stdout is not None:
            print(status.stdout, end="")
            for line in status.stdout.splitlines():
                if line.startswith("REAL_BATCH "):
                    summary["real batch"] = line.removeprefix("REAL_BATCH ")
                    summary[name] = "FAIL" if status.returncode else line.split()[1]
    print(summary)
    return int("FAIL" in summary.values() or "INCOMPLETE" in summary.values())


if __name__ == "__main__":
    raise SystemExit(main())
