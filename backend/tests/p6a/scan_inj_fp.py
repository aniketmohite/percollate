import sys, tempfile
from pathlib import Path
from app.tender import document
from app.tender.extract import sentences
from app.agent.untrusted import looks_injected
def main():
    for f in sys.argv[1:]:
        doc = document.parse_pdf(Path(f), Path(tempfile.mkdtemp()))
        lines = [l['text'] for p in doc['pages'] for l in p['lines']]
        sents = [s['text'] for s in sentences(doc)]
        fl = [t for t in lines if looks_injected(t)]; fs = [t for t in sents if looks_injected(t)]
        print(Path(f).name, 'lines', len(lines), 'flagged', len(fl), '| sentences', len(sents), 'flagged', len(fs))
        for t in (fs + fl)[:8]: print('    ', t[:160])
if __name__ == '__main__': main()
