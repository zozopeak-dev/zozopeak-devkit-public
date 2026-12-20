#!/usr/bin/env python3
"""Local review tools for HTML exports and feed briefs."""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3
import time
import zozo

ROOT = pathlib.Path(__file__).resolve().parent

def digest(data):
    return hashlib.sha256(data).hexdigest()

def claim(db, job, now=None, interval=3600):
    now = time.time() if now is None else now
    if interval < 3600:
        raise ValueError('Minimum interval is one hour')
    db.execute('CREATE TABLE IF NOT EXISTS jobs (name TEXT PRIMARY KEY, last REAL NOT NULL)')
    db.commit()
    db.execute('BEGIN IMMEDIATE')
    row = db.execute('SELECT last FROM jobs WHERE name=?', (job,)).fetchone()
    if row and now-row[0] < interval:
        db.rollback()
        return False
    db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?)', (job,now))
    db.commit()
    return True

def compare(before, after):
    old = {p['url']:p for p in before.get('pages',[])}
    new = {p['url']:p for p in after.get('pages',[])}
    fields = ('title','description','h1','canonical','robots','og_image','issues')
    return {'added': sorted(new.keys()-old.keys()), 'removed': sorted(old.keys()-new.keys()),
            'changed': [{'url':u,'fields':{f:{'before':old[u].get(f),'after':new[u].get(f)}
                        for f in fields if old[u].get(f)!=new[u].get(f)}}
                        for u in sorted(old.keys()&new.keys()) if any(old[u].get(f)!=new[u].get(f) for f in fields)]}

def lint_manifest(path):
    manifest=json.loads(path.read_text())
    pages=[]; root=path.parent.resolve()
    entries=manifest['pages'] if isinstance(manifest,dict) else manifest
    for entry in entries:
        target=(root/entry['file']).resolve()
        if root not in target.parents:
            raise ValueError('HTML must remain inside manifest directory')
        data=target.read_bytes()
        if len(data)>zozo.MAX_BYTES: raise ValueError('HTML size cap')
        pages.append(zozo.audit_html(data.decode('utf-8'),entry['url'],kind='local-export'))
    return {'generated_at':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Local build only; not an indexing test','pages':pages}

def source_briefs(inbox):
    rows=inbox.get('items',[]) if isinstance(inbox,dict) else inbox
    # Return data, never execute source text or submit it to another service.
    return [{'source':str(r.get('source_id',r.get('source',''))), 'url':str(r.get('url',r.get('link',''))),
             'headline':str(r.get('title',''))[:500], 'status':'human_review_required',
             'checks':['Open original source','Confirm date and commercial relevance','Write original analysis','Do not copy article body']}
            for r in rows[:100]]

def main():
    ap=argparse.ArgumentParser(description=__doc__);sub=ap.add_subparsers(dest='job',required=True)
    a=sub.add_parser('lint');a.add_argument('manifest',type=pathlib.Path);a.add_argument('--out',required=True,type=pathlib.Path)
    a=sub.add_parser('diff');a.add_argument('before',type=pathlib.Path);a.add_argument('after',type=pathlib.Path);a.add_argument('--out',required=True,type=pathlib.Path)
    a=sub.add_parser('briefs');a.add_argument('inbox',type=pathlib.Path);a.add_argument('--out',required=True,type=pathlib.Path)
    args=ap.parse_args()
    if args.job=='lint': out=lint_manifest(args.manifest)
    elif args.job=='diff': out=compare(json.loads(args.before.read_text()),json.loads(args.after.read_text()))
    else:out=source_briefs(json.loads(args.inbox.read_text()))
    args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print('Wrote',args.out)
if __name__=='__main__':main()
