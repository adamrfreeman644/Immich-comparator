"""Comparator-owned summary export; no API calls or personal metadata."""
import json
import os
from pathlib import Path
import tempfile
import threading
from datetime import datetime, timezone

MAX_COUNT=10000000
_LOCK=threading.Lock()
_GENERATION=0

def begin_scan():
    with _LOCK:return _GENERATION

def invalidate_generation():
    global _GENERATION
    with _LOCK:
        _GENERATION+=1
        return _GENERATION


def _now():
    return datetime.now(timezone.utc).isoformat()


def _checked(n):
    if type(n) is not int or not 0<=n<=MAX_COUNT:raise ValueError('Bad count')
    return n


def summarize(groups, reviewed_ids, protection_confirmed, saved_count, observed_at=None):
    """Only counts leave a complete scan. Category and IDs are consumed locally."""
    eligible={g['id'] for g in groups if g['category']!='Protected'}
    protected=len(groups)-len(eligible)
    reviewed=len(eligible.intersection(reviewed_ids))
    metrics={'duplicateGroups':_checked(len(groups)),'eligibleGroups':_checked(len(eligible)),
             'protectedGroups':_checked(protected),'currentReviewedGroups':_checked(reviewed),
             'pendingGroups':_checked(len(eligible)-reviewed),
             'savedReviewPlans':_checked(saved_count),
             'protectionConfirmed':bool(protection_confirmed),'scanValid':True}
    return {'version':1,'kind':'immich-comparator','observedAt':observed_at or _now(),'metrics':metrics}


def invalidated(saved_count, protection_confirmed, observed_at=None):
    # Classifications and reviewed revision counts may have changed.
    # Do not present these as current after settings/review change or scan failure.
    return {'version':1,'kind':'immich-comparator','observedAt':observed_at or _now(),
            'metrics':{'scanValid':False,'savedReviewPlans':_checked(saved_count),
                       'protectionConfirmed':bool(protection_confirmed)}}


def publish(report, generation):
    with _LOCK:
        if generation!=_GENERATION:return False
        _write(report)
        return True

def _write(report):
    directory=os.environ.get('COMPARATOR_WIDGET_REPORT_DIR')
    if not directory:return
    dest=Path(directory)/'immich-comparator.json'
    fd,name=tempfile.mkstemp(prefix='.comparator-widget-',dir=directory)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as handle:
            json.dump(report,handle,separators=(',',':'),allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(),0o640)
        os.replace(name,dest)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass
