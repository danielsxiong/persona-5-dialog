// Optional offline lessons. The reader supplies the passage order, dictionary and grammar packs.
const prep = (() => {
  const storageKey = 'p5r-prep-v1';
  let memory;
  let temporary = false;
  function progress() {
    if (!temporary) {
      try {
        const saved = JSON.parse(localStorage.getItem(storageKey));
        if (Array.isArray(saved?.known) && saved.scores && typeof saved.scores === 'object') {
          memory = saved;
        } else memory = null;
      } catch { temporary = true; }
    }
    return memory ||= {known: [], scores: {}};
  }

  function lessonLink(c, label) {
    const a = link(label, '#prep/' + c.id);
    a.className = 'prep-link';
    return a;
  }

  // Don't use internal term IDs for progress. They can change on a dictionary rebuild.
  const keyFor = ([word, reading, , part]) => JSON.stringify([word, reading, part]);
  const count = (map, key) => map.set(key, (map.get(key) || 0) + 1);
  // Only generic nouns: narrative names can otherwise be interpreted as dictionary words.
  const nouns = new Set(`開始 現場 敵 反応 階段 警備 方向 方法 状況 作戦 攻撃 防御 仲間 声 体力 行動 回復 準備 戦闘 連絡 目標 目的 部屋 場所 入口 出口 近く 向こう 道 途中 最後 最初 機会 対応 理由 関係 仕事 相手 一緒 時間 学校 先生 生徒 授業 勉強 教室 学生 先輩 教師 高校生 部活 成績 宿題 電話 友達 家族 感謝 相談 言葉 記憶 予定 結果 意味 自分 約束 必要 問題 気持ち 確認 心配 安心 期待 変化 事実 本当 努力 返事 正解 正直 興味 理解 意見 説明 協力 失礼 無理 大丈夫 用意 注意 大事 大切 自信 大変 簡単 普通 特別 最近 今後 今度 今回 明日 今日 昨日 毎日 一人 一度 朝 昼 夜 夕方 朝食 店 駅 料理 お金 生活 仕事 理解 成功 本気 様子 気分 迷惑 周り 世間 社会 世話 調子 経験 大人 子供 事情 気配 様子 直接 食事 返事 自由 外 前 後 心 気 力 顔 手 頭 足 目 名前 家 夢 危険 安全 移動 変 妙 上手い 一番 仕方 練習`.split(' '));
  const basic = new Set('する なる ある いる ない いい そう やる くる いう いく みる よい できる くれる よく おく どう もう ちょっと まだ もっと とても'.split(' '));
  function useful([word, , , part]) {
    if (nouns.has(word)) return true;
    return ['Verb','Adjective','Na-adjective','Adverb'].includes(part)
      && word.length > 1 && !/^[ァ-ヴー]+$/.test(word);
  }

  async function vocabulary(rows) {
    if (!vocabularyTerms) vocabularyTerms = unpack(vocabularyData.terms);
    const terms = await vocabularyTerms;
    const counts = new Map();
    function add(matches) {
      for (let j = 2; j < (matches?.length || 0); j += 3) count(counts, matches[j]);
    }
    if (!rows) vocabularyData.casino.forEach(add);
    else {
      const groups = groupByPack(rows, 1000);
      await Promise.all([...groups].map(async ([id, indices]) => {
        const pack = vocabularyData.chunks[id];
        if (!pack) return;
        const words = await unpack(pack);
        for (const i of indices) add(words[i]);
      }));
    }
    const saved = new Set(savedWords().map(keyFor));
    const items = [];
    for (const [id, n] of counts) {
      const term = terms[id];
      if (!useful(term)) continue;
      const key = keyFor(term);
      const score = Math.log2(1 + n) * (basic.has(term[0]) ? .22 : 1) + (saved.has(key) ? 1 : 0);
      items.push({term, n, key, score, id});
    }
    items.sort((a,b) => b.score - a.score || a.id - b.id);
    return items;
  }

  function groupByPack(rows, size) {
    const groups = new Map();
    for (const n of rows) {
      const id = Math.floor(n / size);
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id).push(n % size);
    }
    return groups;
  }

  // Form labels for the rule tables in tools/build_grammar.py. Never show sentence text.
  const forms = `なければならない なきゃいけない なくてはいけない なくてもいい かもしれない てはいけない てもいい てください ないでください てくれる てくれた てくれて てもらう てあげる てほしい てしまう てしまった てみる ておく ている ていた ていない ています ていく てくる てから ながら ことができる ことになる ことにする ことがある ようにする ようになる んだけど んですが んだよ んです んだ んじゃない のか という っていう と思う と思って について によって にとって に対して として しかない じゃない じゃん ませんでした ません ました ましょう でした でしょう だろう かな よね なんとか とか なんて なんか のに ので けれども から いない いません ほうがいい は が を に へ で の も と って か ね よ よな ぞ ぜ な さ わ し ば まで より だけ しか でも ばかり ほど くらい など たり て だ です ます た ない ず たい られる れる せる ちゃう そう らしい べし みたい`.split(' ');
  async function grammar(rows) {
    const counts = new Map();
    function add(sentences) {
      for (const [, , notes] of sentences || []) {
        for (const [, , id] of notes) if (forms[id]) count(counts, id);
      }
    }
    const rules = await loadGrammar('rules');
    if (!rows) Object.values(await loadGrammar('casino')).forEach(add);
    else await Promise.all([...groupByPack(rows, 10000)].map(async ([id, indices]) => {
      const pack = await loadGrammar(String(id));
      for (const i of indices) add(pack[i]);
    }));
    const rank = ([id, n]) => Math.log2(n + 1) * (id < 72 || id >= 109 ? 4 : 1);
    return [...counts].sort((a,b) => rank(b) - rank(a) || a[0] - b[0])
      .slice(0,5).map(([id,n]) => [forms[id], ...rules[id].slice(0,2), n]);
  }

  function action(text, handler, cls) {
    const node = el('button', text, cls);
    node.type = 'button';
    node.onclick = handler;
    return node;
  }

  function shuffle(array) {
    const copy = [...array];
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  }
  function passageLabel(c, index) {
    // Route names and arc titles can identify characters or reveal future events.
    if (c.id === 'casino') return 'Opening';
    const title = /^Passage \d+$/.test(c.title) ? c.title : 'Passage ' + index;
    return c.date ? title.replace('Passage ', '#') + ' · ' + c.date : title;
  }

  async function open(root, c) {
    root.className = 'prep';
    prepLink.href = '#prep/' + c.id;
    const read = () => link('Read passage →', '#read/' + c.id);
    const top = el('div', null, 'prep-top');
    const picker = select('Passage', chapters.map((p,i) => [String(p.id),passageLabel(p,i)]),
      String(c.id), id => {location.hash = 'prep/' + id;});
    picker.firstChild.remove();
    picker.querySelector('select').setAttribute('aria-label','Choose a passage');
    top.append(picker, read());
    const title = el('h2','Prep lesson');
    title.tabIndex = -1;
    root.append(top, title);
    title.focus({preventScroll:true});
    const status = el('p', 'Gathering study words…', 'muted');
    status.setAttribute('role','status');
    root.append(status);
    const rows = c.id === 'casino' ? null : groupRows(c.rows).flatMap(g => passageRows(c,g));
    let items;
    try {
      items = await vocabulary(rows);
    } catch {
      status.textContent = 'Vocabulary could not load. Try reloading or jump straight to the passage.';
      return;
    }
    if (!root.isConnected) return;
    const state = progress();
    const known = new Set(state.known);
    const total = items.reduce((sum,item) => sum + item.n, 0);
    const focus = items.filter(item => !known.has(item.key)).slice(0,50);
    const summary = el('div',null,'prep-summary');
    const meter = el('div',null,'prep-meter');
    meter.setAttribute('role','status');
    const detail = el('div');
    const level = el('strong');
    const reason = el('div',null,'prep-note');
    const result = el('div',null,'prep-note');
    detail.append(level,reason,result);
    const start = action('Quick quiz', () => quiz(), 'prep-primary');
    summary.append(meter, detail, start);
    const warning = el('small');
    warning.setAttribute('role','status');
    function updateSummary() {
      const hits = items.reduce((sum,item) => sum + (known.has(item.key) ? item.n : 0), 0);
      const percent = total ? Math.floor(100 * hits / total) : 0;
      meter.style.setProperty('--coverage', percent + '%');
      meter.textContent = percent + '%';
      meter.setAttribute('aria-label', percent + '% study word coverage');
      level.textContent = 'Study word coverage';
      reason.textContent = hits + ' of ' + total + ' occurrences marked known, including repeats.';
      const last = state.scores[c.id];
      result.textContent = last ? 'Last quiz · ' + last : 'No dialogue or story summaries shown.';
      start.disabled = items.length < 2;
      warning.textContent = temporary ? 'Storage unavailable. Progress lasts until you close or reload this page.' : '';
      warning.hidden = !temporary;
    }
    function save() {
      if (!temporary) {
        try { localStorage.setItem(storageKey, JSON.stringify(state)); }
        catch { temporary = true; }
      }
      updateSummary();
    }
    const body = el('div',null,'prep-body');
    const tabs = el('div',null,'prep-tabs');
    tabs.setAttribute('role','group');
    tabs.setAttribute('aria-label','Lesson sections');
    const sections = {'Words':words, 'Grammar':patterns, 'Known':learned};
    for (const [label, fn] of Object.entries(sections)) {
      tabs.append(action(label, () => switchTo(fn)));
    }
    const bottom = el('div',null,'prep-bottom');
    bottom.append(el('small','Progress stays in this browser on this device.'), read());
    status.remove();
    root.append(summary, warning, tabs, body, bottom, dictionaryCredit());
    let active, grammarPromise;
    function switchTo(fn) {
      active = fn;
      for (const b of tabs.children) {
        b.setAttribute('aria-pressed', String(sections[b.textContent] === fn));
      }
      start.hidden = fn === quiz;
      body.replaceChildren();
      fn();
    }

    function mark(item, button) {
      // Merge progress if another tab made changes since the lesson opened.
      const latest = progress();
      const current = new Set(latest.known);
      if (known.has(item.key)) {
        current.delete(item.key);
        if (!focus.includes(item) && focus.length < 50) focus.push(item);
      } else current.add(item.key);
      known.clear();
      current.forEach(key => known.add(key));
      state.known = [...known];
      state.scores = latest.scores;
      memory = state;
      save();
      if (active === learned) learned();
      else {
        syncButton(button, item);
        const more = body.querySelector('.prep-refresh');
        if (more) more.hidden = !focus.every(x => known.has(x.key));
      }
    }
    function syncButton(button, item) {
      const checked = known.has(item.key);
      button.setAttribute('aria-pressed', String(checked));
      button.textContent = checked ? '✓ Known' : 'I know this';
      button.setAttribute('aria-label', (checked ? 'Unmark ' : 'Mark as known · ') + item.term[0]);
    }
    function wordRow(item) {
      const [word,reading,meaning] = item.term;
      const entry = el('li', null, 'prep-row');
      const jp = el('div',null,'prep-jp');
      jp.lang = 'ja';
      jp.append(el('strong',word));
      if (word !== reading && /[一-龯々]/.test(word)) jp.append(el('span',reading));
      const gloss = el('div', null, 'prep-gloss');
      gloss.append(el('div',meaning),el('small', item.n + (item.n === 1 ? ' occurrence' : ' occurrences')));
      const button = action('', () => mark(item, button),'prep-check');
      syncButton(button,item);
      entry.append(jp,gloss,button);
      return entry;
    }
    function words() {
      const line = el('p',null,'muted');
      const list = el('ol',null,'prep-list');
      const more = action('Show 10 more', () => show(true),'prep-more');
      function show(extend) {
        const offset = list.children.length;
        for (const item of focus.slice(offset,offset+10)) list.append(wordRow(item));
        more.hidden = list.children.length >= focus.length;
        line.textContent = focus.length
          ? 'Showing ' + list.children.length + ' of ' + focus.length + ' study words. Frequent and saved words come first.'
          : 'You know all the study words here. Review them in Known or start reading.';
        if (extend) list.children[offset]?.querySelector('button').focus({preventScroll:true});
      }
      show(false);
      body.replaceChildren(line,list,more);
      if (focus.length && items.some(item => !focus.includes(item) && !known.has(item.key))) {
        const next = action('Get the next words', refresh, 'prep-refresh');
        next.hidden = !focus.every(x => known.has(x.key));
        body.append(next);
      }
    }
    function refresh() {
      focus.splice(0,focus.length,...items.filter(item => !known.has(item.key)).slice(0,50));
      words();
    }
    function learned() {
      const list = el('ul',null,'prep-list');
      for (const item of items) if (known.has(item.key)) list.append(wordRow(item));
      body.replaceChildren(el('p',list.children.length
        ? 'Words you know in this passage. Select a checkmark to put a word back in review.'
        : 'Select “I know this” in Words to build your list across passages.', 'muted'), list);
    }
    async function patterns() {
      const info = el('p','Checking grammar patterns…','muted');
      body.append(info);
      try {
        grammarPromise ||= grammar(rows);
        const notes = await grammarPromise;
        if (!info.isConnected) return;
        info.textContent = notes.length ? 'Patterns to listen for. Automatic matches can vary by context.' : 'No patterns found for this passage.';
        for (const [form,name,explanation,n] of notes) {
          const entry = el('div', null, 'prep-row');
          const jp = el('strong',form,'prep-jp');
          jp.lang = 'ja';
          const text = el('div');
          text.append(el('strong',name),el('div',explanation));
          entry.append(jp,text,el('small',n + '×'));
          body.append(entry);
        }
      } catch {
        grammarPromise = null;
        info.textContent = 'Grammar notes could not load. Select Grammar to retry.';
      }
    }
    function quiz(retry) {
      active = quiz;
      start.hidden = true;
      for (const b of tabs.children) b.setAttribute('aria-pressed','false');
      const pool = focus.slice(0, Math.max(10, body.querySelectorAll('.prep-check').length));
      const unknown = pool.filter(x => !known.has(x.key));
      const picks = retry || shuffle(unknown.length ? unknown : pool.length ? pool : items).slice(0,5);
      const missed = [];
      let index = 0;
      function step() {
        const card = el('div',null,'prep-quiz');
        body.replaceChildren(card);
        const heading = el('h3');
        heading.tabIndex = -1;
        card.append(heading);
        if (index === picks.length) {
          const score = (index - missed.length) + ' / ' + index;
          const latest = progress();
          state.known = latest.known;
          state.scores = {...latest.scores, [c.id]:score};
          memory = state;
          save();
          heading.textContent = 'Quiz complete · ' + score;
          card.append(el('p',missed.length ? 'Give these another try.' : 'All correct. Ready for the passage?'));
          for (const {term:[word, reading, meaning]} of missed) {
            card.append(el('p',word + ' (' + reading + ') — ' + meaning));
          }
          if (missed.length) card.append(action('Retry missed words', () => quiz(missed),'prep-primary'));
          card.append(action('Back to words',() => switchTo(words)),read());
        } else {
          const target = picks[index];
          const [word,reading,meaning] = target.term;
          heading.textContent = 'Question ' + (index+1) + ' of ' + picks.length;
          const prompt = el('strong',word,'prep-prompt');
          prompt.lang = 'ja';
          const choices = el('div',null,'prep-options');
          const feedback = el('p');
          feedback.setAttribute('role','status');
          card.append(prompt, el('p','Which meaning matches this word?'), choices, feedback);
          const options = [target];
          const glosses = new Set();
          const senses = item => item.term[2].split('; ').map(s => s.toLowerCase().split(' (')[0]);
          senses(target).forEach(s => glosses.add(s));
          const others = shuffle(items).sort((a,b) =>
            Number(b.term[3] === target.term[3]) - Number(a.term[3] === target.term[3]));
          for (const item of others) {
            if (options.some(opt => opt.term[0] === item.term[0]) || senses(item).some(s => glosses.has(s))) continue;
            options.push(item);
            senses(item).forEach(s => glosses.add(s));
            if (options.length === 4) break;
          }
          function answer(item,button) {
            const correct = item === target;
            if (!correct) missed.push(target);
            for (const b of choices.children) b.disabled = true;
            button.classList.add(correct ? 'correct' : 'missed');
            choices.querySelector('[data-answer]').classList.add('correct');
            feedback.textContent = (correct ? 'Correct! ' : 'Review this one. ') + word
              + (reading !== word ? ' (' + reading + ')' : '') + ' — ' + meaning;
            const next = action(++index === picks.length ? 'See results' : 'Next question', step,'prep-primary');
            card.append(next);
            next.focus({preventScroll:true});
            next.scrollIntoView({block:'nearest'});
          }
          for (const item of shuffle(options)) {
            const b = action(item.term[2].split('; ').slice(0,2).join('; '), () => answer(item,b));
            if (item === target) b.dataset.answer = '';
            choices.append(b);
          }
        }
        heading.focus({preventScroll:true});
        card.scrollIntoView({block:'nearest'});
      }
      step();
    }
    updateSummary();
    switchTo(words);
  }
  return {open,lessonLink};
})();
