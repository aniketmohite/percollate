import sys, tempfile
from pathlib import Path
from app.tender import document
from app.tender.extract import mechanism_hits, sentences
def main():
    for f in sys.argv[1:]:
        doc = document.parse_pdf(Path(f), Path(tempfile.mkdtemp()))
        sents = sentences(doc)
        hits = [(s['page'], mechanism_hits(s['text']), s['text'][:200]) for s in sents if mechanism_hits(s['text'])]
        print('====', Path(f).name, len(sents), 'sentences;', len(hits), 'hits')
        for h in hits[:10]: print('   p', h[0], h[1][0][0], '|', h[2])
if __name__ == '__main__': main()
