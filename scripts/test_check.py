"""Strict diagnostics must fail closed on inference errors, including unreadable files."""
if not __debug__:
    raise SystemExit('optimized Python disables assertions')
import sys
from unittest.mock import patch
import cinematic_frame as c
with patch.object(sys,'argv',['frame','--self-check','--strict']),patch('vision.infer',side_effect=RuntimeError('model failed')),patch('matching.person_area',return_value=0),patch('subject_colour.person_mask',return_value=True):
    assert c.main()==1
print("strict diagnostics PASS")
