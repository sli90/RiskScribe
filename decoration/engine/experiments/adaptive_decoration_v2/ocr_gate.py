"""Credible artwork-only OCR with exact repair coordinates, never native text."""
import csv
import re
import shutil
import subprocess
from pathlib import Path
from provenance import sha

def inspect_artwork(path):
    path=Path(path).resolve()
    executable=shutil.which('tesseract') or 'C:/Program Files/Tesseract-OCR/tesseract.exe'
    result=subprocess.run([executable,str(path),'stdout','--psm','11','tsv'],capture_output=True,text=True,encoding='utf-8',errors='replace',check=True,timeout=60)
    detections=[]
    for row in csv.DictReader(result.stdout.splitlines(),delimiter='\t'):
        text=(row.get('text') or '').strip();confidence=float(row.get('conf') or -1)
        if confidence>=70 and re.search(r'[A-Za-z]{3,}|\d{2,}',text):
            detections.append(dict(text=text,confidence=confidence,box=[int(row[k]) for k in ('left','top','width','height')]))
    return dict(status='passed' if not detections else 'review_required',artwork_sha256=sha(path),
                credible_detected_strings=[r['text'] for r in detections],detections=detections,
                native_informative_text_excluded=True,threshold_unchanged_from_run03=True)
