"""Reuse the preserved methodology implementation; never edit it in place."""
from __future__ import annotations
import importlib.util
from pathlib import Path
import sys
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
BASE_METHOD=HERE.parent/'methodology_model_comparison'
spec=importlib.util.spec_from_file_location('_actual_blueprint_method_runtime',BASE_METHOD/'runtime.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PIPELINE=base.PIPELINE
EXPERIMENTS=base.EXPERIMENTS
SOURCE=base.SOURCE
load=base.load

def modules():
    result=base.modules()
    if str(HERE) in sys.path:sys.path.remove(str(HERE))
    sys.path.insert(0,str(HERE))
    return result

historical_policy=base.historical_policy
