#!/usr/bin/env python3
"""Structural and provenance smoke checks for 03_domain_knowledge photo-first v0.2."""
from pathlib import Path
from collections import Counter
import json,csv,sys,hashlib
root=Path(__file__).resolve().parents[1]
def readjl(p):
    return [json.loads(x) for x in (root/p).read_text(encoding='utf8').splitlines() if x.strip()]
errors=[]
def check(value,message):
    if not value:errors.append(message)
sources=readjl('knowledge/sources.jsonl')
models=readjl('knowledge/models.jsonl')
concepts=readjl('knowledge/concepts.jsonl')
families=readjl('knowledge/families.jsonl')
hypotheses=readjl('knowledge/hypotheses_NOT_RESPONDENT_FACTS.jsonl')
usage=readjl('knowledge/usage.jsonl')
assets=readjl('stimuli/manifest.jsonl')
source_ids={x['id'] for x in sources}
for label,collection in [('sources',sources),('models',models),('concepts',concepts),('families',families),('hypotheses',hypotheses),('usage',usage),('assets',assets)]:
    ids=[x['id'] for x in collection]
    check(len(ids)==len(set(ids)),label+' duplicate IDs')
    for x in collection:
        for sid in x.get('source_ids',x.get('sources',[])):
            check(sid in source_ids,f'{label}:{x["id"]} missing source {sid}')
check(len(hypotheses)==14,'expected 14 hypotheses')
for h in hypotheses:
    check(h['priming_allowed'] is False and h['statistical_frequency_interpretation'] is False,'unsafe hypothesis '+h['id'])
for m in models:
    check(m.get('verification') and m.get('source_ids'),'model missing provenance '+m['id'])
model_ids={m['id'] for m in models}
for item in usage:
    check(bool(item.get('text')) and bool(item.get('terms')) and bool(item.get('source_locator')), 'usage missing content/provenance '+item['id'])
    check(item.get('source_type') in ('FIELD_CONTEXT','DEVICE_VERIFIED'), 'invalid usage source type '+item['id'])
    if item.get('source_type')=='DEVICE_VERIFIED':
        check(item.get('model_scope') in model_ids,'usage missing valid model scope '+item['id'])
photos=[x for x in assets if x['type']=='real_product_photo']
collections=[x for x in assets if x['type']=='photo_collection']
check(len(photos)>=12,'expected >=12 real product photo references')
check(len(collections)==6,'expected six VIS photo collections')
photo_ids={p['id'] for p in photos}
for g in collections:
    check(g.get('photo_ids') is not None,'missing photo collection candidates '+g['id'])
    check(all(x in photo_ids for x in g.get('photo_ids',[])),'unknown image in collection '+g['id'])
    check(g.get('interview_default')=='hidden','unsafe default for collection '+g['id'])
for p in photos:
    for field in ['image_url','source_page','cache_target','license','brand','model']:
        check(bool(p.get(field)),p['id']+' missing '+field)
    check(p.get('interview_default')=='hidden',p['id']+' default display not hidden')
    check(p.get('description_is_not_participant_fact') is True,p['id']+' missing evidence separation')
    local=p.get('local_path')
    if p.get('download_status')=='cached':
        check(bool(local) and (root/local).exists(),'photo cache mismatch '+p['id'])
        if local and (root/local).exists() and p.get('sha256'):
            check(hashlib.sha256((root/local).read_bytes()).hexdigest()==p['sha256'],'photo checksum mismatch '+p['id'])
    else:
        check(not local,'uncached photo claims local_path '+p['id'])
with (root/'asr/hotwords.csv').open(encoding='utf-8-sig',newline='') as f:
    terms=list(csv.DictReader(f))
values=[x['term'].casefold() for x in terms]
check(len(values)==len(set(values)),'ASR hotword duplicates')
for x in terms:check(1<=int(x['boost_hint'])<=5,'invalid weight '+x['term'])
for path in ['README.md','AGENTS.md','stimuli/gallery.html','stimuli/photo_collections.json','stimuli/fetch_photos.py','stimuli/photo_index.csv','docs/01_integration_contract.md']:
    check((root/path).exists(),'missing file '+path)
if errors:
    print('FAIL:',len(errors))
    for err in errors:print(' -',err)
    sys.exit(1)
print('PASS:',len(sources),'sources,',len(models),'models,',len(concepts),'concepts,',len(hypotheses),'hypotheses,',len(usage),'usage records,',len(terms),'ASR terms,',len(photos),'product photos,',len(collections),'visual groups')
print('Cached product photos:',sum(x['download_status']=='cached' for x in photos),'of',len(photos))
