"""Only configure the stock CLI client's transport budget; never call an API.

The bundled image CLI is executed directly and remains byte-identical. Its
OpenAI constructor otherwise defaults to two hidden transport retries. This
isolated child-process bootstrap sets that constructor default to zero so each
of the user's three semantic jobs can dispatch at most one HTTP request.
"""
import json
import os
from pathlib import Path
import sys

try:
    import openai
    constructor=openai.OpenAI.__init__
    defaults=constructor.__kwdefaults__
    if not isinstance(defaults,dict) or 'max_retries' not in defaults:
        raise RuntimeError('Installed OpenAI constructor has no configurable retry default.')
    previous=defaults['max_retries'];defaults['max_retries']=0
    if constructor.__kwdefaults__['max_retries']!=0:raise RuntimeError('Retry default was not configured.')
    receipt=os.environ.get('RISKSCRIBE_IMAGE_BUDGET_RECEIPT')
    if not receipt:raise RuntimeError('The isolated budget receipt path is required.')
    path=Path(receipt);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(schema='riskscribe.image_cli_transport_budget.v1',
        configured=True,previous_default_max_retries=previous,max_retries=0,
        openai_sdk_version=openai.__version__,sdk_source_modified=False,cli_source_modified=False,
        image_api_called_by_bootstrap=False,pid=os.getpid()),indent=2)+'\n',encoding='utf-8')
except BaseException as error:
    # sitecustomize errors normally allow Python to continue. Fail closed here
    # so an unconfigured CLI can never dispatch a request with hidden retries.
    sys.stderr.write('Strict image-call budget setup failed: '+type(error).__name__+'\n')
    os._exit(74)
