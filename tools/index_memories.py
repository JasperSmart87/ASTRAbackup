"""Refresh Astra's non-destructive memory catalog and optionally back it up."""
from pathlib import Path
import argparse
import json
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import memory_catalog

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup',action='store_true')
    args=parser.parse_args()
    report=memory_catalog.sync()
    report['databases']=memory_catalog.sync_databases()
    report['stats']=memory_catalog.stats()
    if args.backup:
        report['backup']=memory_catalog.backup(memory_catalog.ROOT/'memory_backups'/
                      ('catalog-'+time.strftime('%Y%m%d-%H%M%S')+'.sqlite3'))
    print(json.dumps(report,indent=2))
    raise SystemExit(1 if report['errors'] or report['databases']['errors'] else 0)
