"""Reproduce the bounded CC0 Oracc sign projection from a pinned ASL input.
This maintainer tool does not download or install anything.
"""
import argparse,hashlib,re,json,unicodedata,zlib
from pathlib import Path
from collections import defaultdict
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('source',type=Path)
parser.add_argument('output',type=Path)
args=parser.parse_args()
src=args.source.read_bytes()
assert hashlib.sha256(src).hexdigest()=='f5cf7a66d381e683e25615c5bb65145870d9d5293dd4d671681d5561cba6c53b'
text=src.decode('utf8')
values=defaultdict(list)
entries=[]
for block in re.finditer(r'^@sign[ \t]+([^\n]+)\n(.*?)^@end sign\b',text,re.M|re.S):
    name,body=block.groups()
    # Only canonical top-level encoded signs; skip form-specific, uncertain,
    # deprecated and language-tagged values, rather than inventing aliases.
    head=re.split(r'^(?:@form(?:[+-])?[ \t]+|@@\s*$)',body,maxsplit=1,flags=re.M)[0]
    ids=re.findall(r'^@oid[ \t]+(o\d+)\s*$',head,re.M)
    glyphs=re.findall(r'^@ucun[ \t]+([^\s]+)\s*$',head,re.M)
    cps=re.findall(r'^@list[ \t]+U\+([0-9A-F]+)\s*$',head,re.M)
    seqs=re.findall(r'^@useq[ \t]+(x[0-9A-Fa-f]+(?:\.x[0-9A-Fa-f]+)*)\s*$',head,re.M)
    if len(ids)!=1 or len(glyphs)!=1:continue
    if len(cps)==1 and len(glyphs[0])==1:
        codes=[int(cps[0],16)]
    elif len(seqs)==1:
        codes=[int(part[1:],16) for part in seqs[0].split('.')]
    else:continue
    if [ord(ch) for ch in glyphs[0]]!=codes or not all(0x12000<=n<=0x1254f for n in codes):continue
    # Require exact direct value; don't strip flags or normalize undefined forms.
    v=sorted(set(re.findall(r'^@v[ \t]+([a-zŋšḫṣṭʾ]+[₀₁₂₃₄₅₆₇₈₉]*)[ \t]*$',head,re.M)))
    if not v:continue
    row={'id':ids[0],'name':name,'glyph':glyphs[0],'unicode':' '.join('U+'+format(n,'X') for n in codes),'readings':v}
    entries.append(row)
    for p in v:values[p].append(row)
ids=[r['id'] for r in entries];glyphs=[r['glyph'] for r in entries]
print('encoded entries',len(entries),'distinct ids',len(set(ids)),'distinct glyphs',len(set(glyphs)),'readings',len(values),'links',sum(map(len,values.values())))
assert len(ids)==len(set(ids))
# Chart-like vowel/consonant syllables. Include documented exact subscripts
# and alternate readings; no assertion these values are exclusively Sumerian.
vc={k:v for k,v in values.items() if re.fullmatch('[aeiu][bdgḫklmnpršstzṣṭŋ][₀₁₂₃₄₅₆₇₈₉]*',k)}
print('VC value labels',len(vc),'unique encoded signs',len({r['id'] for v in vc.values() for r in v}))
for key in ('ab','ap','ab₂','ap₂','eb','ib','ip','an','gu','gu₂','gu₃'):
 print(key,[(r['name'],r['glyph'],r['id'],r['unicode']) for r in values[key]])
data={'source':'https://github.com/oracc/osl/blob/6eab9ceaa0a4e779033806517262e990094949d9/00lib/osl.asl','sha256':hashlib.sha256(src).hexdigest(),'license':'CC0','scope':'Canonical signs and complete Unicode sequences with explicit plain unflagged values; cuneiform script, not exclusively Sumerian, and not semantic translation. Form-specific and uncertain/deprecated values excluded.','entries':entries}
raw=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf8')
assert hashlib.sha256(raw).hexdigest()=='c74ea009549ea4fbd705bc9b2381a9609fc876decb3bb32b0bbbef1355a6eeab'
compressed=zlib.compress(raw,9)
assert hashlib.sha256(compressed).hexdigest()=='84d18a5ffc145cdb7c99060ae8f19379080debf3e942db1f07ad5a026282a902'
args.output.write_bytes(compressed)
print('compact UTF8 bytes',len(raw),'compressed bytes',len(compressed))
