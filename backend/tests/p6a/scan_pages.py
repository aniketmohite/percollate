import sys, tempfile
from pathlib import Path
from app.tender import document
def main():
    for f in sys.argv[1:]:
        doc = document.parse_pdf(Path(f), Path(tempfile.mkdtemp()))
        st = {}
        for p in doc['pages']: st[p['status']] = st.get(p['status'], 0) + 1
        print(Path(f).name, st, 'ocr_pages', doc['ocr_pages'][:20])
if __name__ == '__main__': main()
