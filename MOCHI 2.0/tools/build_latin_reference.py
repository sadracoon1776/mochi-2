"""Build a read-only Lewis & Short reference from a locally obtained Perseus XML.
No text feeds the model trainer. Requires lxml only for this offline build step.
"""
import argparse, hashlib, json, lzma, sqlite3, unicodedata, shutil
from pathlib import Path
from lxml import etree

def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold()) if unicodedata.category(c)!="Mn").strip()
def build(source,path):
    if path.exists(): raise FileExistsError(path)
    con=sqlite3.connect(path)
    con.execute("CREATE TABLE entry (id TEXT PRIMARY KEY, lemma TEXT NOT NULL, headword TEXT NOT NULL, body TEXT NOT NULL)")
    con.execute("CREATE INDEX entry_lemma ON entry(lemma)")
    con.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    source_sha=hashlib.sha256(source.read_bytes()).hexdigest()
    count=0
    for _,entry in etree.iterparse(str(source),events=("end",),tag="entryFree",load_dtd=False,no_network=True,resolve_entities=False,recover=False):
        head=entry.get("key","")
        ident=entry.get("id","")
        body=" ".join("".join(entry.itertext()).split())
        if not head or not ident or not body: raise ValueError("Malformed lexical entry")
        con.execute("INSERT INTO entry VALUES(?,?,?,?)",(ident,normalized(head),head,body))
        count+=1
        entry.clear()
        while entry.getprevious() is not None: del entry.getparent()[0]
    meta={"source":"Lewis & Short, A Latin Dictionary (Oxford, 1879), Perseus Digital Library",
          "source_url":"https://github.com/PerseusDL/lexica/blob/master/CTS_XML_TEI/perseus/pdllex/lat/ls/lat.ls.perseus-eng2.xml",
          "credit":"Text provided by Perseus Digital Library, https://www.perseus.tufts.edu/, with National Endowment for the Humanities funding.",
          "license":"CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/",
          "transformation":"XML entries converted to plain text; whitespace normalized; diacritic-insensitive index; markup not retained.",
          "source_sha256":source_sha,"count":str(count)}
    con.executemany("INSERT INTO metadata VALUES(?,?)",meta.items())
    con.commit();con.execute("VACUUM");con.close()
    return meta
def main():
    p=argparse.ArgumentParser();p.add_argument("source",type=Path);p.add_argument("database",type=Path);p.add_argument("archive",type=Path);a=p.parse_args()
    meta=build(a.source,a.database)
    with a.database.open("rb") as src,lzma.open(a.archive,"wb",preset=6) as out: shutil.copyfileobj(src,out)
    meta.update(database_bytes=a.database.stat().st_size,archive_bytes=a.archive.stat().st_size,
        database_sha256=hashlib.sha256(a.database.read_bytes()).hexdigest(),archive_sha256=hashlib.sha256(a.archive.read_bytes()).hexdigest())
    print(json.dumps(meta,indent=2))
if __name__=="__main__":main()
