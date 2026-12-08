"""Build the reader's bilingual PDF. Requires reportlab, lxml and a Japanese TrueType font."""
import argparse
import base64
import gzip
import json
import re
from collections import defaultdict
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from lxml import html
from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

RUBY = re.compile('￹([^￺]*)￺([^￻]*)￻')
KANA_SIZE = 5.5
TOKEN = re.compile(r'[A-Za-z0-9]+(?:[’\'-][A-Za-z0-9]+)*|\s+|.', re.S)
W, H = A4
LEFT, JP, EN, RIGHT = 32, 110, 339, W - 32
FONT = 'Dialogue'
SIZE = 9
INK = HexColor('#262529')
MUTED = HexColor('#605952')
RED = HexColor('#93362f')
RULE = HexColor('#d9d4ca')


@lru_cache(maxsize=65536)
def glyph_width(text, size):
    return pdfmetrics.stringWidth(text, FONT, size)


def wrap(text, width, size):
    lines = []
    line = ''
    length = 0
    for token in TOKEN.findall(text):
        if token.isspace():
            token = ' '
        amount = glyph_width(token, size)
        if line and length + amount > width:
            lines.append(line.rstrip())
            line = ''
            length = 0
        if token == ' ' and not line:
            continue
        if amount > width:
            for char in token:
                advance = glyph_width(char, size)
                if line and length + advance > width:
                    lines.append(line)
                    line = ''
                    length = 0
                line += char
                length += advance
        else:
            line += token
            length += amount
    if line:
        lines.append(line.rstrip())
    return lines


def ruby_lines(text, width):
    # Each annotation and its base stay together. Extra-wide readings reserve
    # horizontal space on both sides of the base word.
    pieces = []
    pos = 0
    for match in RUBY.finditer(text):
        pieces.extend((c, '') for c in text[pos:match.start()])
        pieces.append(match.groups())
        pos = match.end()
    pieces.extend((c, '') for c in text[pos:])
    lines = []
    line = []
    x = 0
    for base, reading in pieces:
        bw = glyph_width(base, SIZE)
        rw = glyph_width(reading, KANA_SIZE)
        advance = max(bw, rw)
        if x and x + advance > width:
            lines.append(line)
            line = []
            x = 0
        line.append((x + (advance-bw)/2, base, bw, x + (advance-rw)/2, reading))
        x += advance
    if line:
        lines.append(line)
    return lines


def draw_ruby_line(canvas, units, y):
    # Draw continuous base characters in one run for text selection and search.
    for is_reading in (False, True):
        obj = canvas.beginText()
        obj.setFillColor(INK)
        size = SIZE
        baseline = y
        if is_reading:
            size = KANA_SIZE
            baseline += 9
        obj.setFont(FONT, size)
        end = -1
        run = []
        start = 0
        for bx, base, bw, rx, reading in units:
            x, word, width = bx, base, bw
            if is_reading:
                if not reading:
                    continue
                x, word, width = rx, reading, glyph_width(reading, KANA_SIZE)
            if abs(x-end) > 0.001 and run:
                obj.setTextOrigin(JP+start, baseline)
                obj.textOut(''.join(run))
                run = []
            if not run:
                start = x
            run.append(word)
            end = x + width
        if run:
            obj.setTextOrigin(JP+start, baseline)
            obj.textOut(''.join(run))
            canvas.drawText(obj)


class Transcript:
    def __init__(self, path, furigana=False):
        self.furigana = furigana
        self.pdf = Canvas(str(path), pagesize=A4, pageCompression=1)
        title = 'Persona 5 Royal | Japanese–English transcript'
        if furigana:
            title += ' with furigana'
        self.pdf.setTitle(title)
        self.section = ''
        self.y = 0
        self.page = 0

    def new_page(self):
        c = self.pdf
        if self.page:
            c.showPage()
        self.page += 1
        c.setFillColor(RED)
        c.setFont('Helvetica-Bold', 9)
        c.drawString(LEFT, H-30, 'PERSONA 5 ROYAL')
        c.setFillColor(MUTED)
        c.setFont('Helvetica', 8)
        c.drawRightString(RIGHT, H-30, self.section)
        c.setStrokeColor(RULE)
        c.line(LEFT,H-38,RIGHT,H-38)
        c.drawRightString(RIGHT,22,str(self.page))
        self.y = H-61

    def heading(self, label, key, level, new=False):
        if new or self.y < 110:
            self.new_page()
        c = self.pdf
        c.bookmarkHorizontalAbsolute(key,self.y+14)
        c.addOutlineEntry(label,key,level,closed=True)
        c.setFillColor(RED)
        size = 12
        if level == 0:
            size = 19
        c.setFont(FONT,size)
        for line in wrap(label,RIGHT-LEFT,size):
            c.drawString(LEFT,self.y,line)
            self.y -= size+4
        self.y -= 5
        if self.furigana:
            self.y -= 7

    def line(self, ref, jp, en, note=''):
        left = wrap(ref,JP-LEFT-10,7)
        if note:
            left += wrap(note,JP-LEFT-10,7)
        step = 13
        gap = 4
        rule_offset = 6
        jp_lines = []
        if self.furigana:
            jp_lines = ruby_lines(jp, EN-JP-12)
            step = 19
            gap = 5
            rule_offset = 12
        else:
            jp_lines = wrap(RUBY.sub(r'\1',jp), EN-JP-12, SIZE)
        cols = [(LEFT,left,7,MUTED),(JP,jp_lines,SIZE,INK),
                (EN,wrap(en,RIGHT-EN,SIZE),SIZE,INK)]
        count = max(1,*(len(lines) for _,lines,_,_ in cols))
        if self.y-step*min(count,45)<38:
            self.new_page()
        for j in range(count):
            if self.y<42:
                self.new_page()
            for x,lines,size,color in cols:
                if j<len(lines):
                    if self.furigana and x == JP:
                        draw_ruby_line(self.pdf, lines[j], self.y)
                        continue
                    self.pdf.setFillColor(color)
                    self.pdf.setFont(FONT,size)
                    self.pdf.drawString(x,self.y,lines[j])
            self.y -= step
        self.pdf.setStrokeColor(RULE)
        self.pdf.setLineWidth(.25)
        self.pdf.line(LEFT,self.y+rule_offset,RIGHT,self.y+rule_offset)
        self.y -= gap


def build(reader, target, font, furigana=False):
    source = reader.read_text(encoding='utf8')
    data = json.loads(source.split('<script>const DATA=',1)[1].split('</script>',1)[0])
    rows = {}
    for block,encoded in re.findall(r'id="part(\d+)">([^<]+)</script>',source):
        for j,record in enumerate(json.loads(gzip.decompress(base64.b64decode(encoded)))):
            if record:
                rows[int(block)*1000+j]=record
    by_file = defaultdict(list)
    owner = {}
    for i,scene in enumerate(data['files']):
        for a,b in scene[2]:
            for n in range(a,b+1):
                owner[n]=i
                by_file[i].append(n)
    assert rows.keys()==owner.keys()
    rl_config.useA85=0
    pdfmetrics.registerFont(TTFont(FONT,str(font)))
    doc = Transcript(target, furigana)
    doc.section='Japanese / English'
    heading = 'Full dialogue transcript'
    edition = 'This bilingual edition uses base Japanese text without furigana.'
    if furigana:
        heading += ' with furigana'
        edition = 'Kana above kanji follow the reader. Automatic readings may be inaccurate for names.'
    doc.heading(heading,'story',0,True)
    for msg in ['Story order follows the reading edition. The complete script library follows the story.',
                'Use the PDF bookmarks to jump to a passage, category or script file.',
                'Columns show the source row or speaker, Japanese, and English. A dash marks a missing language.',
                'Source: Jo-Mako’s Persona 5 Royal workbook. Story order: Timrod’s Royal playthrough.',
                edition]:
        doc.pdf.setFont(FONT,9)
        doc.pdf.setFillColor(INK)
        doc.pdf.drawString(LEFT,doc.y,msg)
        doc.y-=16
    def row(n,note=''):
        _,jp,en,who,ref=rows[n]
        label=str(n)
        if ref:
            label=ref
        details=' · '.join(filter(None,(who,note)))
        doc.line(label,jp or '—',en or '—',details)
    for ch in data['routes']:
        title=' · '.join(filter(None,[ch['date'],ch['title']]))
        doc.section='Story order'
        doc.heading(title,'passage-'+str(ch['id']),1,True)
        if ch['id']=='casino':
            fragment=source.split('<template id="casinoScenes">',1)[1].split('</template>',1)[0]
            for sec in html.fragment_fromstring(fragment,create_parent=True).xpath('./section'):
                doc.heading(sec.findtext('h3'),'casino-'+sec.get('id'),2)
                for node in sec.xpath('./div[contains(@class,"line")]'):
                    for ruby in node.xpath('.//ruby'):
                        rt = ruby.find('rt')
                        if rt is None:
                            continue
                        reading = rt.text_content()
                        rt.drop_tree()
                        if furigana:
                            ruby.text = '￹' + ruby.text_content() + '￺' + reading + '￻'
                    jp,en,meta=node.xpath('./div')
                    doc.line(' '.join(meta.itertext()),jp.text_content(),en.text_content())
            continue
        prev=None
        for n in ch['rows']:
            if prev and ch['id']!=2 and owner[n]==owner[prev] and 1<n-prev<=5:
                for k in range(prev+1,n):
                    if owner.get(k)==owner[n]:
                        row(k,'Script order')
            note='Text match'
            if str(n) in ch['frames']:
                note='Screen match'
            row(n,note)
            prev=n
    doc.section='Script library'
    doc.heading('Complete script library','library',0,True)
    groups=sorted(range(len(data['files'])),key=lambda i:(data['files'][i][1],data['files'][i][0]))
    total=0
    for group,indices in groupby(groups,key=lambda i:data['files'][i][1]):
        doc.section='Script library / '+group
        doc.heading(group,'category-'+group,1)
        for i in indices:
            doc.heading(data['files'][i][0],'file-'+str(i),2)
            for n in by_file[i]:
                row(n)
                total+=1
    assert total==len(rows)
    doc.pdf.save()
    print(f'{doc.page:,} pages; {total:,} library entries; {len(data["routes"])} story passages',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reader',type=Path,default=Path('index.html'))
    parser.add_argument('--output',type=Path,default=None)
    parser.add_argument('--font',type=Path,required=True)
    parser.add_argument('--furigana',action='store_true',help='Print kana above the Japanese text')
    args=parser.parse_args()
    if args.output is None:
        filename = 'Persona 5 Royal Transcript.pdf'
        if args.furigana:
            filename = 'Persona 5 Royal Transcript - Furigana.pdf'
        args.output = Path(filename)
    build(args.reader,args.output,args.font,args.furigana)
