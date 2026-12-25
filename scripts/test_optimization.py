if not __debug__:
    raise SystemExit("optimized Python disables assertions")

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from test_audit import run
import safeguards
import vision


class Optimization(unittest.TestCase):
    def test_bad_model(self):
        with TemporaryDirectory() as root:
            for name in vision.FILES.values():
                path = Path(root)/name
                path.write_bytes(b'wrong')
                with self.assertRaisesRegex(ValueError, name):
                    vision.model_bytes(path)

    def test_oversized_final_manifest(self):
        with TemporaryDirectory() as root:
            photo = Path(root)/'job.png'
            meta = Path(root)/'job_meta.json'
            with self.assertRaisesRegex(ValueError, 'oversized'):
                with safeguards.staged([photo,meta],False) as tmp:
                    tmp.write_bytes(b'image')
                    tmp.with_name(meta.name).write_text(json.dumps(dict(task={},note='a'*65480)))
            self.assertFalse(photo.exists())
            self.assertFalse(meta.exists())

    def test_portrait_event(self):
        with TemporaryDirectory() as root:
            d = Path(root)
            src = d/'src.png'
            Image.new('RGB',(100,100),'gray').save(src)
            run(src,d/'c.png','--mode','outpaint-canvas','--format','portrait20','--target-height',150)
            Image.new('RGB',(100,150),'gray').save(d/'g.png')
            log = run(src,d/'m.png','--mode','merge','--generated',d/'g.png','--meta',d/'c_meta.json')
            event = json.loads(log.split('result_json=')[1].splitlines()[0])
            self.assertEqual(event['format'],'portrait20')
            self.assertIn('low_texture',event['review_reasons'])
            self.assertTrue(event['review'])


if __name__=='__main__':
    unittest.main()
