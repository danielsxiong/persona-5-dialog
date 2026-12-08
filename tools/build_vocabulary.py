"""Build the reader's study index from a current JMdict Simplified English .tgz.

Source releases: https://github.com/scriptin/jmdict-simplified/releases
Requires fugashi with UniDic (or unidic-lite), plus lxml.
Rebuild with: python tools/build_vocabulary.py index.html JMdict.tgz vocabulary-data.js
"""

import argparse
import base64
from collections import defaultdict
from functools import lru_cache
import gzip
import io
import json
from pathlib import Path
import re
import tarfile

from fugashi import Tagger
from lxml import html


KANJI = re.compile(r'[一-龯々]')
RUBY = re.compile(r'￹([^￺]*)￺([^￻]*)￻')
PARTS = {'名詞', '動詞', '形容詞', '形状詞', '副詞', '感動詞'}
KANA = str.maketrans({code: code - 96 for code in range(0x30A1, 0x30F7)})


def encode(value):
    data = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
    return base64.b64encode(gzip.compress(data, mtime=0)).decode()


def dictionary(archive):
    with tarfile.open(archive) as package:
        source = package.extractfile(package.next())
        data = json.load(io.TextIOWrapper(source, encoding='utf-8'))
    index = defaultdict(dict)
    for word in data['words']:
        for kana in word['kana']:
            reading = kana['text']
            allowed = kana['appliesToKanji']
            spellings = [(k['text'], k['common']) for k in word['kanji']
                         if '*' in allowed or k['text'] in allowed]
            spellings.append((reading, False))
            for spelling, common in spellings:
                glosses = []
                for sense in word['sense']:
                    kanji = sense['appliesToKanji']
                    readings = sense['appliesToKana']
                    if ('*' not in kanji and spelling not in kanji
                            or '*' not in readings and reading not in readings):
                        continue
                    if {'arch', 'obs', 'obsc'} & set(sense['misc']):
                        continue
                    for gloss in sense['gloss']:
                        if gloss['lang'] == 'eng' and gloss['text'] not in glosses:
                            glosses.append(gloss['text'])
                if glosses:
                    priority = int(common or kana['common'])
                    normalized = reading.translate(KANA)
                    existing = index[spelling].get(normalized)
                    if existing is None or priority > existing[0]:
                        index[spelling][normalized] = (priority, glosses[:4])
    return index, data['dictDate']


def build(reader, archive, output):
    index, date = dictionary(archive)
    tagger = Tagger()
    terms = []
    term_ids = {}

    def lookup(spelling, reading, common_only=False):
        options = index.get(spelling)
        if not options:
            return None
        if reading not in options:
            if reading or len(options) != 1:
                return None
            reading = next(iter(options))
        priority, glosses = options[reading]
        if common_only and not priority:
            return None
        key = spelling, reading
        if key not in term_ids:
            term_ids[key] = len(terms)
            terms.append([spelling, reading.translate(KANA), '; '.join(glosses)])
        return term_ids[key]

    @lru_cache(maxsize=16384)
    def token_ids(marked_text, curated=False):
        readings = {}
        offset = 0

        def unmark(match):
            nonlocal offset
            word, reading = match.groups()
            start = match.start() - offset
            if curated:
                readings[start, start + len(word)] = reading
            offset += len(match[0]) - len(word)
            return word

        text = RUBY.sub(unmark, marked_text)
        tokens = list(tagger(text))
        spans = []
        cursor = 0
        for token in tokens:
            start = text.index(token.surface, cursor)
            cursor = start + len(token.surface)
            spans.append((start, cursor))
        ids = []
        i = 0
        while i < len(tokens):
            token = tokens[i]
            feature = token.feature
            i += 1
            if feature.pos1 not in PARTS or feature.pos2 == '固有名詞':
                continue
            # UniDic can split common compounds such as a noun plus a suffix.
            following = tokens[i:i + 1]
            if following and feature.pos1 == '名詞':
                next_token = following[0]
                next_feature = next_token.feature
                compound = token.surface + next_token.surface
                if (next_feature.pos1 in {'名詞', '接尾辞'} and KANJI.search(compound)
                        and compound in text and feature.kana and next_feature.kana):
                    start, end = spans[i - 1][0], spans[i][1]
                    reading = readings.get((start, end), feature.kana + next_feature.kana)
                    term_id = lookup(compound, reading.translate(KANA), True)
                    if term_id is not None:
                        ids.append(term_id)
                        i += 1
                        continue
            spelling = feature.orthBase
            if not spelling or len(spelling) < 2 and not KANJI.search(spelling):
                continue
            reading = feature.kanaBase
            if token.surface == spelling:
                reading = readings.get(spans[i - 1], reading)
            if reading:
                reading = reading.translate(KANA)
            term_id = lookup(spelling, reading)
            if term_id is not None:
                ids.append(term_id)
        return list(dict.fromkeys(ids))

    source = reader.read_text(encoding='utf-8-sig')
    casino = re.search(r'<template id="casinoScenes">(.*?)</template>', source, re.S)[1]
    casino_doc = html.fragment_fromstring(casino, create_parent=True)
    casino_ids = []
    for line in casino_doc.xpath('.//*[@class="ja"]'):
        for reading in list(line.iterdescendants('rt')):
            ruby = reading.getparent()
            ruby.text = '￹' + ruby.text + '￺' + reading.text_content() + '￻'
            reading.drop_tree()
        casino_ids.extend(token_ids(line.text_content(), curated=True))
    chunks = {}
    for part, encoded in re.findall(r'id="part(\d+)">([A-Za-z0-9+/=]+)</script>', source):
        rows = json.loads(gzip.decompress(base64.b64decode(encoded)))
        values = {}
        for i, row in enumerate(rows):
            if row and row[1]:
                ids = token_ids(row[1])
                if ids:
                    values[i] = ids
        chunks[part] = encode(values)
    if not chunks or not casino_ids:
        raise ValueError('Missing transcript or prologue data in reader')
    data = dict(date=date, terms=encode(terms), casino=list(dict.fromkeys(casino_ids)), chunks=chunks)
    notice = ('// Vocabulary adapted from JMdict (© EDRDG), through JMdict Simplified.\n'
              '// https://www.edrdg.org/edrdg/licence.html | https://creativecommons.org/licenses/by-sa/4.0/\n')
    output.write_text(notice + 'window.personaVocabulary = '
                      + json.dumps(data, separators=(',', ':')) + ';\n', encoding='utf-8')
    print(f'{len(terms):,} terms across {len(chunks)} transcript chunks')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reader', type=Path)
    parser.add_argument('dictionary', type=Path, help='JMdict Simplified English JSON .tgz')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.reader, args.dictionary, args.output)
