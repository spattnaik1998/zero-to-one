"""Verify retained replay evidence before activating a SQL builder snapshot."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from research_data.database import connect
from verify_rebuild import verify


def activate(target,expected,work=None):
    evidence = None
    if work is not None:
        verify(work,target)
        evidence = hashlib.sha256((work/"validation.json").read_bytes()).digest()
    with connect() as db:
        db.execute("EXEC research.activate_snapshot ?,?,?",target,expected,evidence)
        active = db.execute("SELECT activation_id,snapshot_id,previous_id FROM research.active_snapshot").fetchone()
        if active is None or active.snapshot_id!=target:
            raise RuntimeError("Activation not confirmed")
        print(json.dumps(dict(activation_id=active.activation_id,snapshot_id=active.snapshot_id,
                              previous_id=active.previous_id)))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--target",type=int,required=True)
    cli.add_argument("--expected",type=int,required=True,help="Current active ID, or 0 for initial activation")
    mode=cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--approve-build",type=Path)
    mode.add_argument("--previously-approved",action="store_true")
    args=cli.parse_args()
    activate(args.target,args.expected,args.approve_build)
