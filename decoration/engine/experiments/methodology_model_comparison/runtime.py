"""Explicit, read-only bindings to the preserved implementation modules."""
from __future__ import annotations
import importlib.util
from pathlib import Path
import sys
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
PIPELINE=HERE.parents[1]
EXPERIMENTS=HERE.parent
SOURCE=PIPELINE/'outputs/frozen_multimodel_20261128_v4'
UNIFIED=EXPERIMENTS/'unified_editorial_pipeline'
FROZEN=EXPERIMENTS/'frozen_multimodel_benchmark'
GENERAL=EXPERIMENTS/'generalized_template_fit'
_MODULES=None

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec);sys.modules[name]=value;spec.loader.exec_module(value)
    return value

def modules():
    global _MODULES
    if _MODULES is None:
        sys.path.insert(0,str(FROZEN))
        import providers,freeze,timing
        sys.path.insert(0,str(GENERAL))
        earlier=load('art_direction',GENERAL/'art_direction.py')
        earlier_image=load('_method_earlier_image',GENERAL/'image_backend.py')
        sys.path.insert(0,str(UNIFIED))
        import common,router,route_a,native,layout
        spread=load('_method_spread_direction',UNIFIED/'art_direction.py')
        prompting=load('_method_spread_prompting',UNIFIED/'prompting.py')
        # Local module imports must remain distinct from archived module names.
        sys.path.insert(0,str(HERE))
        _MODULES=dict(p=providers,freeze=freeze,timing=timing,common=common,router=router,
            route=route_a,native=native,layout=layout,earlier=earlier,earlier_image=earlier_image,
            spread=spread,prompting=prompting)
    return _MODULES

def historical_policy():
    m=modules()
    return m['p'].read(PIPELINE.parent/'config/historical_policy.json')
