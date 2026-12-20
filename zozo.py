#!/usr/bin/env python3
"""Zozopeak offline SEO audit and review-only RSS inbox. Python 3.10+, stdlib."""
import argparse
import collections
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3
import urllib.parse as up
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

MAX_BYTES = 2_000_000
ROOT = pathlib.Path(__file__).resolve().parent

def xml_root(data):
    if len(data) > MAX_BYTES or b'\x00' in data or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('Oversize XML or DTD/entity declaration rejected')
    return ET.fromstring(data)

def text(el):
    return ' '.join(''.join(el.itertext()).split()) if el is not None else ''

def safe_url(url, hosts):
    p = up.urlsplit(url)
    if p.scheme != 'https' or p.username or p.password or p.port not in (None,443) or p.hostname not in hosts:
        raise ValueError('HTTPS allowlisted hostname required; no credentials or custom ports')
    return p

class SEOParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title=[];self.headings=[];self.meta={};self.canonicals=[];self.ld=[]
        self.in_title=False;self.in_h1=False;self.h1=[];self.in_ld=False;self.buffer=[];self.lang=''
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='html': self.lang=a.get('lang','')
        if tag=='title':self.in_title=True
        if tag=='h1': self.in_h1=True;self.h1=[]
        if tag=='meta':self.meta[(a.get('name') or a.get('property') or '').lower()]=a.get('content','')
        if tag=='link' and 'canonical' in a.get('rel','').lower().split():self.canonicals.append(a.get('href',''))
        if tag=='script' and a.get('type','').lower()=='application/ld+json':self.in_ld=True;self.buffer=[]
    def handle_data(self,data):
        if self.in_title:self.title.append(data)
        if self.in_h1:self.h1.append(data)
        if self.in_ld:self.buffer.append(data)
    def handle_endtag(self,tag):
        if tag=='title':self.in_title=False
        if tag=='h1' and self.in_h1:self.headings.append(' '.join(''.join(self.h1).split()));self.in_h1=False
        if tag=='script' and self.in_ld:self.ld.append(''.join(self.buffer));self.in_ld=False

def audit_html(html,url,status=200,kind='local-export'):
    p=SEOParser();p.feed(html);title=' '.join(''.join(p.title).split()); issues=[]
    if status!=200:issues.append('http_not_200')
    if not title:issues.append('missing_title')
    if not p.meta.get('description'):issues.append('missing_description')
    if len(p.headings)!=1:issues.append('review_h1_count')
    if not p.lang:issues.append('missing_language')
    if len(p.canonicals)!=1:issues.append('review_canonical_count')
    elif up.urljoin(url,p.canonicals[0])!=url:issues.append('review_canonical_target')
    robots=p.meta.get('robots','')
    if 'noindex' in robots.lower():issues.append('noindex_observed')
    brand=up.urlsplit(url).path.rsplit('/',1)[-1].lower()
    if brand and title.lower().count(brand)>1:issues.append('review_repeated_brand')
    if not p.meta.get('og:image'):issues.append('missing_og_image')
    bad=0
    for chunk in p.ld:
        try:json.loads(chunk)
        except ValueError:bad+=1
    if bad:issues.append('invalid_json_ld_syntax')
    return dict(url=url,status=status,evidence_kind=kind,title=title,description=p.meta.get('description',''),h1=p.headings,canonical=p.canonicals,robots=robots,lang=p.lang,og_image=p.meta.get('og:image',''),json_ld_blocks=len(p.ld),invalid_json_ld=bad,issues=issues)

def audit_snapshot(snapshot):
    pages=[]; sitemap_count=None
    for p in snapshot['pages']:
        if up.urlsplit(p['url']).path=='/sitemap.xml':
            root=xml_root(p['body'].encode());sitemap_count=len(root.findall('{*}url'))
        elif '<html' in p['body'].lower():pages.append(audit_html(p['body'],p['url'],p['status'],p.get('kind','unknown')))
    counts=collections.Counter(p['title'] for p in pages if p['title'])
    for p in pages:
        if counts[p['title']]>1:p['issues'].append('duplicate_title_in_sample')
    return dict(captured_at=snapshot.get('captured_at'),generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),scope='Sample only. HTML metadata checks do not establish indexing, rankings, speed, rich-result eligibility or all rendered content.',sitemap_url_entries=sitemap_count,pages=pages)

def feed_items(data,source_id,hosts):
    root=xml_root(data);is_atom=root.tag.endswith('feed');out=[]
    entries=root.findall('{*}entry') if is_atom else root.findall('./channel/item')
    for e in entries[:100]:
        if is_atom:
            links=[x.get('href','') for x in e.findall('{*}link') if x.get('rel','alternate')=='alternate']
            link=links[0] if links else '';title=text(e.find('{*}title'));published=text(e.find('{*}published')) or text(e.find('{*}updated'))
        else:
            link=text(e.find('link'));title=text(e.find('title'));published=text(e.find('pubDate'))
        try:
            safe_url(link,hosts)
        except ValueError:continue
        link=up.urlunsplit(up.urlsplit(link)._replace(fragment=''))
        uid=hashlib.sha256((source_id+'\n'+link).encode()).hexdigest()
        out.append(dict(id=uid,source=source_id,title=title[:500],url=link,published=published[:100],status='needs_review'))
    return out

def save_items(path,items):
    path=pathlib.Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE IF NOT EXISTS inbox (id TEXT PRIMARY KEY, source TEXT, title TEXT, url TEXT, published TEXT, status TEXT, retrieved_at TEXT)')
        before=c.total_changes
        for i in items:c.execute('INSERT OR IGNORE INTO inbox VALUES (?,?,?,?,?,?,?)',(i['id'],i['source'],i['title'],i['url'],i['published'],'needs_review',dt.datetime.now(dt.timezone.utc).isoformat()))
        return c.total_changes-before

def main():
    ap=argparse.ArgumentParser(description=__doc__);s=ap.add_subparsers(dest='cmd',required=True)
    a=s.add_parser('audit');a.add_argument('--snapshot',required=True);a.add_argument('--out',required=True)
    a=s.add_parser('audit-files');a.add_argument('--manifest',required=True);a.add_argument('--out',required=True)
    a=s.add_parser('rss');a.add_argument('--source',required=True);a.add_argument('--manifest',default=str(ROOT/'config/sources.json'));a.add_argument('--input',required=True);a.add_argument('--db',default=str(ROOT/'reports/inbox.sqlite'));a.add_argument('--out',default=str(ROOT/'reports/rss-inbox.json'))
    args=ap.parse_args()
    if args.cmd=='audit':result=audit_snapshot(json.loads(pathlib.Path(args.snapshot).read_text()))
    elif args.cmd=='audit-files':
        manifest=pathlib.Path(args.manifest).resolve();m=json.loads(manifest.read_text());pages=[]
        for p in m['pages']:
            file=(manifest.parent/p['file']).resolve()
            if not file.is_relative_to(manifest.parent):raise ValueError('HTML file must be inside manifest folder')
            if file.stat().st_size>MAX_BYTES:raise ValueError('HTML file cap exceeded')
            pages.append({'url':p['url'],'status':200,'kind':'local-export','body':file.read_text()})
        result=audit_snapshot({'pages':pages})
    else:
        m=json.loads(pathlib.Path(args.manifest).read_text());source=next((x for x in m['sources'] if x['id']==args.source),None)
        if not source or not source.get('enabled') or not source.get('permission_basis'):ap.error('Source disabled or permission basis missing')
        data=pathlib.Path(args.input).read_bytes()
        items=feed_items(data,source['id'],source['item_hosts']);inserted=save_items(args.db,items)
        result={'source':source['id'],'new_items':inserted,'items':items,'note':'Metadata and links only. Untrusted source text, review before use. No article copying, publishing, coupon validity claims or live site writes.'}
    out=pathlib.Path(args.out);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({'output':str(out),'pages':len(result.get('pages',[])),'new_items':result.get('new_items')}))
if __name__=='__main__':main()
