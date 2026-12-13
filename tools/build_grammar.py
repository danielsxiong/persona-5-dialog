"""Generate sentence notes for the static reader. Requires fugashi, unidic-lite and lxml.

Run: python tools/build_grammar.py index.html grammar
Each pack covers 10,000 rows. A note points into the Japanese base text by
Unicode character offset so the original text and furigana stay in the reader.
"""
import argparse
import base64
import gzip
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from fugashi import Tagger
from lxml import html

tagger = Tagger()
rules = []
counts = Counter()
ruby_pattern = re.compile(r'￹([^￺]*)￺[^￻]*￻')
sentence_pattern = re.compile(r'[^。！？!?]*[。！？!?]+[」』”）)]*|[^。！？!?]+$')
japanese = re.compile(r'[一-龯々ぁ-んァ-ヶ]')
nouns = {'名詞', '代名詞', '接尾辞', '形状詞'}
predicates = {'動詞', '形容詞', '助動詞'}


def rule(title, explanation):
    rules.append([title, explanation])
    return len(rules) - 1


# Longer expressions take precedence over their individual particles.
phrases = {
    'なければならない': rule('Obligation', 'Literally “if you don’t, it won’t do.” Together these negatives mean “must” or “have to.”'),
    'なきゃいけない': rule('Obligation', 'なきゃ shortens なければ. The whole expression means “have to do it.”'),
    'なくてはいけない': rule('Obligation', 'This says that leaving the action undone would be unacceptable, so it means “must.”'),
    'なくてもいい': rule('No obligation', 'The negative form plus てもいい means it is fine to skip the action.'),
    'かもしれない': rule('Possibility', 'The speaker leaves room for doubt. Read the preceding idea as “might” or “maybe.”'),
    'てはいけない': rule('Prohibition', 'The action before て is forbidden. In English, “mustn’t” or “can’t.”'),
    'てもいい': rule('Permission', 'It is okay to do the preceding action. With a question ending, it asks permission.'),
    'てください': rule('Polite request', 'The verb’s て-form plus ください asks the listener to do something.'),
    'ないでください': rule('Negative request', 'ないで plus ください asks someone to please avoid doing the action.'),
    'てくれる': rule('A favor', 'Someone does the action for the speaker or someone close to them. As a question, it can ask for a favor.'),
    'てくれた': rule('A favor in the past', 'くれた presents the action as something someone did for the speaker or their group.'),
    'てくれて': rule('Receiving a favor', 'くれる frames the action as a favor to the speaker. The final て can link it to thanks or another reaction.'),
    'てもらう': rule('Receiving help', 'The speaker describes having someone do something for them, from the recipient’s point of view.'),
    'てあげる': rule('Doing a favor', 'The subject does something for someone else. This can sound generous or a little patronizing.'),
    'てほしい': rule('A wish about someone else', 'The speaker wants someone to do the action before て.'),
    'てしまう': rule('All the way through', 'しまう can mark completion or suggest the result was unintended or regrettable.'),
    'てしまった': rule('Completed action', 'しまった shows the action has finished, often with a sense of “ended up doing it.”'),
    'てみる': rule('Trying something', 'The speaker tries doing the action to see how it goes.'),
    'ておく': rule('Preparing ahead', 'Do something in advance, or leave the result in place for later.'),
    'ている': rule('Action or state', 'て + いる describes an action in progress, a habit, or the state left by an earlier action.'),
    'ていた': rule('Past action or state', 'て + いた describes what was happening or what state held at an earlier time.'),
    'ていない': rule('Negative state', 'The negative of ている. It can mean “isn’t doing” or “hasn’t done” depending on the verb.'),
    'ています': rule('Polite action or state', 'This is the polite form of ている. It describes an ongoing action, a habit, or a resulting state.'),
    'ていく': rule('Change from here on', 'The action moves away from the speaker or continues into the future.'),
    'てくる': rule('Movement toward here', 'The action comes toward the speaker or has developed up to now. It can also mean going to do something and returning.'),
    'てから': rule('Sequence', 'The action before てから happens first. Read it as “after doing…”'),
    'ながら': rule('At the same time', 'After a verb stem this means “while doing.” The main action usually comes later.'),
    'ことができる': rule('Ability', 'こと turns the preceding action into a noun-like unit. できる says it is possible.'),
    'ことになる': rule('Outcome', 'The preceding action becomes the outcome or arrangement, often through circumstances.'),
    'ことにする': rule('Decision', 'The speaker or subject decides to do what comes before こと.'),
    'ことがある': rule('Experience or frequency', 'After a past verb this means “have done before.” After a nonpast verb it can mean “sometimes do.”'),
    'ようにする': rule('Making an effort', 'The speaker makes a point of bringing about the preceding action or state.'),
    'ようになる': rule('Change over time', 'A new habit, ability, or state develops. Read this as “come to” or “become able to.”'),
    'んだけど': rule('Giving background', 'んだ explains the situation and けど softens it. This can lead into a request or leave room for a response.'),
    'んですが': rule('Polite lead-in', 'んです gives background. が softens the statement and can invite help or a reply.'),
    'んだよ': rule('Emphasized explanation', 'んだ presents an explanation and よ draws the listener’s attention to it.'),
    'んです': rule('Polite explanation', 'ん is the conversational form of の. It frames the statement as an explanation or asks for one in a question.'),
    'んだ': rule('Explanatory tone', 'Short for のだ. The speaker presents this as an explanation, realization, or relevant background.'),
    'んじゃない': rule('Checking an inference', 'Short for のではない. With questioning intonation this often suggests “isn’t it…?” or “maybe…”'),
    'のか': rule('Questioning the situation', 'の frames the preceding idea as something to explain. か turns it into a question, sometimes one the speaker asks themselves.'),
    'という': rule('Quoting or naming', 'と marks the words or idea and いう links them to what follows, as in “called…” or “the idea that…”'),
    'っていう': rule('Casual quotation', 'A conversational version of という, used to name something or introduce an idea.'),
    'と思う': rule('An opinion', 'と marks the thought and 思う means “think.” Everything before と is what the speaker thinks.'),
    'と思って': rule('A thought as background', 'と marks what someone thought. 思って connects that thought to a following action or explanation.'),
    'について': rule('About a subject', 'The noun before について is the subject being discussed or considered.'),
    'によって': rule('Depending on or by', 'This can name a cause, a method, the agent of a passive verb, or what a result depends on.'),
    'にとって': rule('Point of view', 'The preceding person or group is the one whose perspective matters.'),
    'に対して': rule('Directed toward', 'The preceding noun is the target of a reaction or attitude. It can also set up a contrast.'),
    'として': rule('In the role of', 'After a noun, として identifies the capacity in which someone acts, as in “as a friend.”'),
    'しかない': rule('Only option', 'しか limits the possibilities and ない excludes the others. After a verb this often means “have no choice but to…”'),
    'じゃない': rule('Casual negative or check', 'A contraction of ではない. It can deny something or, with a questioning tone, ask for agreement.'),
    'じゃん': rule('Casual emphasis', 'A shortened じゃない often used to point something out or seek agreement, like “see?” or “right?”'),
    'ませんでした': rule('Polite past negative', 'ません makes the verb negative. でした places that negative statement in the past.'),
    'ません': rule('Polite negative', 'This replaces ます to say someone does not or will not do something. With か it can be an invitation.'),
    'ました': rule('Polite past', 'The polite ending ます changes to ました for a completed or past action.'),
    'ましょう': rule('Polite suggestion', 'Often “let’s…” or, with か, “shall we?” It can also offer to do something.'),
    'でした': rule('Polite past', 'The past of です, used after a noun or な-adjective to say what something was.'),
    'でしょう': rule('Polite guess or check', 'The speaker expects this is true or invites agreement. Tone distinguishes “probably” from “right?”'),
    'だろう': rule('Guess or check', 'The speaker makes an inference or invites confirmation. It often translates as “probably” or “right?”'),
    'かな': rule('Wondering aloud', 'A soft “I wonder…” ending. The speaker may be thinking aloud or gently asking for a response.'),
    'よね': rule('Seeking agreement', 'よ puts forward the speaker’s view and ね checks whether the listener shares it.'),
    'なんとか': rule('Somehow', 'Read this as one expression meaning “somehow” or “one way or another.” It can also stand in for a forgotten name.'),
    'とか': rule('Giving an example', 'とか leaves the list open. After a noun it suggests “things or people like that.” After a clause it can introduce something heard or suggested.'),
    'なんて': rule('Highlighting an example', 'This singles out a word or whole idea for a reaction. Context can give it surprise, disbelief, or dismissal.'),
    'なんか': rule('Casual softening', 'After a noun this can mean “something like…” or downplay it. On its own it can mean “somehow” or “kind of.”'),
    'のに': rule('Unexpected contrast', 'After a clause, のに often means “even though.” It sets up a result that goes against expectations.'),
    'ので': rule('Reason', 'The clause before ので gives the reason for what follows. It often sounds softer than から.'),
    'けれども': rule('Contrast', 'This connects two thoughts with “but” or softens a lead-in to what follows.'),
    'から': rule('Starting point', 'The preceding expression gives the source or starting point in place or time.'),
    'いない': rule('Absence', 'いる means “to be there” for a person or animal. Drop る and add ない to say someone is absent.'),
    'いません': rule('Polite absence', 'This is the polite negative of いる. It says a person or animal is absent.'),
    'ほうがいい': rule('Advice', 'A past-form verb plus ほうがいい recommends doing it. A negative verb recommends avoiding it.'),
}
for forms in [
    ('かもしれない', 'かも知れない', 'かもしれません'), ('てもいい', 'ても良い'),
    ('てください', 'て下さい'), ('てほしい', 'て欲しい'), ('んだ', 'のだ'),
    ('という', 'と言う'), ('じゃない', 'ではない'), ('だろう', 'だろ'),
    ('かな', 'かしら'), ('なんとか', '何とか'), ('けれども', 'けれど', 'けど'),
    ('ほうがいい', '方がいい', '方が良い', 'ほうが良い'),
]:
    for alias in forms[1:]:
        phrases[alias] = phrases[forms[0]]
for form, key in list(phrases.items()):
    if form.startswith('て'):
        phrases['で' + form[1:]] = key

particles = {
    'は': rule('Topic or contrast', 'は is pronounced わ here. It sets up what the speaker is talking about and can contrast it with another possibility.'),
    'が': rule('Subject', 'が marks who or what the following statement describes. With a question word such as 誰, it asks who fills that role.'),
    'を': rule('Object', 'を is pronounced お. It marks what an action affects, or a route or place someone moves through or leaves.'),
    'に': rule('Target or time', 'Look at the verb after に. It can point to a destination, a recipient, a time, or where someone or something exists.'),
    'へ': rule('Direction', 'へ is pronounced え as a particle. It points toward a destination.'),
    'で': rule('Place or means', 'で gives the setting for an action, the means used to do it, or a cause.'),
    'の': rule('Linking nouns', 'The first noun describes or identifies the second. Read the second noun as the main one, then use the first to narrow it down.'),
    'も': rule('Including another case', 'も includes this item in what was said, like “also” or “too.” With a negative it can mean “either” or “even.”'),
    'と': rule('Together or quoted', 'Between nouns と can mean “and.” Before an action it may name a companion, or mark words someone says or thinks.'),
    'って': rule('Casual topic or quotation', 'After a topic, って can stand in for は. Before a speech or thought verb it marks what was said or thought.'),
    'か': rule('Question or alternative', 'か can introduce a question within a longer sentence or separate possibilities, like “whether” or “or.”'),
    'ね': rule('Shared feeling', 'The speaker invites the listener to agree or share the reaction, much like “isn’t it?”'),
    'よ': rule('Emphasis', 'よ directs the listener’s attention to the statement. It can sound informative, reassuring, or insistent.'),
    'よな': rule('Confirmation', 'A familiar ending that asks for agreement or reassures the speaker, like “right?”'),
    'ぞ': rule('Forceful ending', 'ぞ adds urgency or determination. It can make a warning or announcement sound quite direct.'),
    'ぜ': rule('Informal emphasis', 'ぜ gives the line an assertive, familiar tone, often among friends.'),
    'な': rule('Reflection', 'At the end of a remark, な can express a feeling or invite agreement. Listen for a reflective “huh” or “isn’t it.”'),
    'さ': rule('Conversational emphasis', 'This adds a casual beat. It can soften a pause mid-sentence or give a statement a confident finish.'),
    'わ': rule('Personal emphasis', 'At the end of a sentence, わ adds the speaker’s own feeling or emphasis. Its tone varies by speaker.'),
    'し': rule('Adding a reason', 'し connects a reason or observation to others. At the end of a line it can leave more reasons unstated.'),
    'ば': rule('Condition', 'ば marks a condition. Read the preceding part as “if…” and look for the result that follows.'),
    'まで': rule('Limit', 'まで marks how far something goes, in time, place, or extent. It can also emphasize an extreme example, “even…”'),
    'より': rule('Comparison', 'より often marks the reference point in a comparison, like “than.” It can also mean “from.”'),
    'だけ': rule('A limit', 'だけ restricts the statement to the preceding item or amount, “only” or “just.”'),
    'しか': rule('Excluding alternatives', 'しか normally pairs with a negative predicate. Together they mean “nothing except” or “only.”'),
    'でも': rule('An example or extreme', 'After a noun, でも can offer an example (“something like…”) or stress an extreme (“even…”).'),
    'ばかり': rule('A focus or limit', 'This can suggest “nothing but.” After a past verb it often means the action just happened.'),
    'ほど': rule('Degree', 'ほど gives a measure or extent. In a negative comparison it can mean “not as … as.”'),
    'くらい': rule('Approximation', 'This gives an approximate amount or degree, and can also set a minimum expectation.'),
    'など': rule('Examples', 'など marks the preceding item as one example in a longer possible list. とか is more conversational.'),
    'たり': rule('Example actions', 'A past stem plus り lists representative actions. A later する often completes the list.'),
    'て': rule('Linking actions', 'The て-form connects this action to what follows. The next verb or ending helps determine the sequence or reason.'),
    'ながら': phrases['ながら'],
}
particles.update({'よぉ': particles['よ'], 'ねえ': particles['ね'], 'なあ': particles['な'],
                  'ぐらい': particles['くらい'], 'だり': particles['たり']})
auxiliaries = {
    'だ': rule('Plain statement', 'だ completes a casual statement after a noun or な-adjective. It often corresponds to “is” or “am.”'),
    'です': rule('Polite statement', 'です makes the sentence polite. After a noun it often works like “is.”'),
    'ます': rule('Polite verb', 'ます attaches to the verb stem to mark politeness. Context tells you whether the action is habitual, present, or future.'),
    'た': rule('Past or completion', 'The ending た, sometimes voiced as だ, marks a past or completed action or state.'),
    'ない': rule('Negative', 'ない makes the preceding verb negative. It can mean “don’t,” “doesn’t,” or “won’t.”'),
    'ず': rule('Negative', 'ず is a negative ending. It can link an action to the next one as “without doing…” or appear as ん in casual speech.'),
    'たい': rule('Desire', 'Replace ます with たい to express “want to do.” The result behaves like an い-adjective.'),
    'られる': rule('Potential or passive', 'られる can express ability or show that someone is affected by an action. It can also show respect. Check who performs the action.'),
    'れる': rule('Passive or respectful form', 'The subject may receive the action rather than perform it. This ending can also show respect toward the person acting.'),
    'せる': rule('Causative', 'The speaker describes making or allowing someone else to do something. Context decides between “make” and “let.”'),
    'ちゃう': rule('Contracted てしまう', 'ちゃう or じゃう can suggest finishing something or ending up doing it, sometimes unintentionally.'),
    'そう': rule('Appearance or report', 'After a stem, そう means “looks like.” After a complete statement, そうだ can mean “I hear that…”'),
    'らしい': rule('Reported or typical', 'This can present information as something heard or inferred, or describe what is typical of someone.'),
    'べし': rule('Expectation', 'べき expresses what someone ought to do or what would be appropriate.'),
    'みたい': rule('Resemblance', 'A casual way to say “looks like” or “seems to be,” based on an impression.'),
}
auxiliaries.update({'させる': auxiliaries['せる'], 'じゃう': auxiliaries['ちゃう']})
question = rule('Question', 'The speaker asks a question or wonders aloud. A rising tone or question mark can do this even without か.')
topic = rule('Casual topic', 'って takes the place of は in this conversational question. The phrase before it is what the speaker wants to know about.')
quote = rule('Quotation', 'This marks the preceding words as the content of what someone says, thinks, or hears.')
but = rule('Trailing off', 'けど usually connects two ideas with “but.” Here the speaker leaves the second idea unstated, inviting the listener to infer it or respond.')
reason = rule('Giving a reason', 'から follows a clause to explain why something happens. A final から can leave the result for the listener to infer.')
contrast = rule('Contrast or softening', 'が after a clause connects it to another thought, like “but.” At the end it can soften a request or objection.')
if_then = rule('Condition or result', 'と after a verb can connect a condition to a natural result, like “when…” or “if…”')
conditional = rule('If or when', 'たら or だら puts the preceding event first as a condition. It can mean “if” or “once that happens.”')
assuming = rule('Taking a premise', 'なら takes an idea as the starting point for what follows, like “if that’s the case…” or “as for…”')
polite_no = rule('Casual obligation', 'なきゃ shortens なければ, “if I don’t.” When the rest is left unsaid, it often means “I have to.”')
link = rule('Linking descriptions', 'This is the connecting form of だ. It links a noun or description to what comes next.')
adjective = rule('Describing a noun', 'な joins a description to the noun that follows. English often puts the adjective directly before the noun.')
nominal = rule('Turning a clause into a noun', 'の lets the preceding action or description act like a noun, such as “doing that” or “the one that…”')
final_no = rule('Explanation or question', 'Sentence-final の can ask for an explanation with a rising tone, or give one with a falling tone.')
command = rule('Direct command', 'This imperative verb form tells the listener to act. It is more forceful than a request with ください.')
prohibit = rule('Prohibition', 'A plain nonpast verb plus final な tells someone “don’t do that.” This is a very direct command.')
volition = rule('Intention or invitation', 'The volitional form expresses a decision or suggests doing something together, like “I’ll…” or “let’s…”')
too_much = rule('Excess', 'Adding すぎる to a stem means doing something too much or being too much of a certain quality.')
progressive = rule('Contraction', 'This is a shortened form of ている or でいる. The omitted い is common in spoken Japanese.')
permission = rule('Even if', 'て or で plus も introduces a condition that does not change the result, like “even if…”')
noun_example = rule('One example among others', 'とか takes the noun before it as one possible example. It leaves room for similar people or things, like “or someone like that.”')
reported = rule('Quoting loosely', 'Here とか marks a rough quotation, like “something about…” or “something along the lines of…”')
shop_example = rule('Why とか?', 'Makoto is looking for someone who might work here. お店の人がいない would simply say there is no staff member around. とか makes a staff member one example, so it sounds more like “a shopkeeper or anyone like that.”')
shop_noun = rule('How the nouns fit together', 'お店 means “shop” and 人 means “person.” の links them. Together they mean someone who works at the shop.')
here = rule('Casual topic', 'ここ means “here” or “this place.” って takes the place of は here. Adding 何 with a rising tone gives “What is this place?”')
shop_but = rule('An unfinished “but”', 'Makoto trails off after けど. She leaves the odd part for you to infer — if this is a shop, where is everybody?')
past_negative = rule('Past negative', 'ない changes to なかった to put the negative in the past, “didn’t” or “wasn’t.”')
negative_link = rule('Negative connection', 'ないで connects a negative action to what follows. It can mean “without doing” or, at the end, ask someone not to do it.')
plain_verb = rule('Plain verb', 'This is the plain nonpast form. It can describe a habit or a future action. Japanese often leaves out who does it.')
plain_adj = rule('Adjective as a statement', 'An い-adjective can finish a casual statement on its own. English usually adds a form of “be.”')
plain_noun = rule('Short noun phrase', 'A noun or name can stand alone as a call, label, or reply. The surrounding lines supply the missing context.')
reaction = rule('Reaction', 'An interjection can form a complete conversational turn by itself. Its force comes from the situation and tone.')
ellipsis = rule('A pause', 'The punctuation represents a pause or hesitation. There are no spoken words here to conjugate.')
fragment = rule('Short utterance', 'This reads as a fragment. Use the previous line to supply the missing context. No specific construction was recognized.')
interrupted = rule('Unfinished thought', 'The speaker breaks off or pauses. A missing ending can leave the action, reaction, or request for the listener to supply.')
noun_clause = rule('Describing a noun', 'The clause before this noun tells you which one the speaker means. Japanese places that description before the noun.')
past_copula = rule('Past statement', 'だった is the past form of だ. It describes what someone or something was.')
doing = rule('Noun plus する', 'する makes an action out of the preceding noun. It is the する part that changes for tense or politeness.')
adverb = rule('Describing an action', 'に lets a description modify the next action or express the state something changes into. For example, 静かに means “quietly.”')
short_adverb = rule('A short reply', 'An adverb can stand alone in conversation. The action or statement it comments on is understood from the exchange.')
short_attributive = rule('Pointing something out', 'This expression usually comes before a noun. In conversation the listener can supply what it refers to, especially when a speaker trails off.')
direct = rule('Short request', 'A verb ending in て or で can act as a casual request. The speaker can leave ください unstated.')
casual_request = rule('Direct request', 'The て-form plus くれ asks the other person to do something for the speaker. It sounds more direct than てください.')
opinion = rule('An impression', 'After a verb stem or adjective stem, そう describes how something looks or seems. The speaker is drawing an inference.')
like = rule('What someone likes', '好き describes a feeling. が marks the person or thing that feeling is directed toward. The person who feels it can be the topic or be left implicit.')
casual_link = rule('Changing the subject', 'This expression shifts attention to another point, much like “still…” or “come to think of it…”')
that_is = rule('Restating an idea', 'This introduces what something means or amounts to. In speech, ってこと is short for ということ.')
soft_thanks = rule('Polite thanks', 'ありがとう expresses thanks. Adding ございます makes the expression more polite.')
discourse = rule('Changing course', 'This connects the line to what came before. As a short turn on its own, it can signal a transition or a goodbye.')
polite_variant = rule('Casual politeness', 'っす is a clipped, informal version of です. It signals some politeness while keeping a casual tone.')
relative_question = rule('What or which', '何 asks for the missing information. A casual question can end here without adding ですか.')
negative_exist = rule('Absence or lack', 'ない can mean that something is missing, unavailable, or does not exist. It is the negative counterpart of ある.')
extension = rule('Drawn-out ending', 'The speaker stretches a sound to express feeling. Read the ending in the tone of the conversation.')

phrases.update({'なきゃ': polite_no, 'ても': permission, 'でも': permission, 'なかった': past_negative,
                'ないで': negative_link, 'だった': past_copula, 'なら': assuming, 'たら': conditional,
                'だら': conditional, 'よな': particles['よな'], 'ここって': here, 'お店の人': shop_noun,
                'それにしても': casual_link, 'てくれ': casual_request, 'でくれ': casual_request,
                'ってこと': that_is, 'って、こと': that_is, 'ありがとうございます': soft_thanks,
                'それじゃ': discourse, 'じゃあ': discourse, 'でしょ': phrases['でしょう'],
                'ようになり': phrases['ようになる'], 'ようになっ': phrases['ようになる'],
                'ようにし': phrases['ようにする'], '方が良さそう': phrases['ほうがいい'],
                'ほうが良さそう': phrases['ほうがいい'], 'っす': polite_variant})
before_no = rule('Link before の', 'After a noun or な-adjective, だ changes to な before explanatory の or ん. Read the two parts together.')
unspecified = rule('An unspecified choice', 'Adding か to a question word leaves the answer open. For example, 何か means “something” and 誰か means “someone.”')
negative_condition = rule('Negative condition', 'ない changes to なけれ before ば. It means “if … does not.” With いけない or a similar ending it signals an obligation.')
quoted_adverb = rule('How something is done', 'と connects a descriptive expression to the verb. It can describe the sound or manner of the action.')
either_way = rule('Either way', 'This means “whichever it is” or “in any case.” The same conclusion holds for both possibilities.')
attempt = rule('Making an attempt', 'A volitional verb plus とする can mean trying or being about to do something.')
appearance = rule('How it seems', 'ような links an impression or comparison to the noun after it, much like “the kind of … that” or “like.”')
negative_adjective = rule('Negative adjective', 'Replace the final い with く and add ない. This negates the quality expressed by the adjective.')
phrases.update({'なければ':negative_condition, 'どちらにせよ':either_way, 'いずれにせよ':either_way,
                'ような':appearance, '何か':unspecified, '誰か':unspecified, 'どこか':unspecified,
                'いつか':unspecified, 'どれか':unspecified})
prefixes = {form[:n] for form in phrases for n in range(1, len(form) + 1)}



# Speech notes show the original wording alongside a more neutral equivalent.
# Test endings and token lemmas where a spelling also occurs inside ordinary words.
def speech(title, standard, explanation):
    rules.append([title, explanation, standard])
    return len(rules)-1


for short, full in {'なきゃ':'なければ', 'じゃん':'じゃない', 'んだ':'のだ', 'んです':'のです',
                    'んだけど':'のだけれど', 'んですが':'のですが', 'んだよ':'のだよ',
                    'っていう':'という', 'ってこと':'ということ', 'じゃない':'ではない',
                    'んじゃない':'のではない', 'だろ':'だろう', 'でしょ':'でしょう'}.items():
    title, explanation = rules[phrases[short]][:2]
    phrases[short] = speech(title, full, explanation)

regional = 'Regional speech'
casual = 'Spoken contraction'
stylized = 'Character voice'
rough = 'Blunt speech'
speech_patterns = [
    (r'(?<=は)やないか(?=[!?！？。])', speech('Kansai-style question', 'じゃないか',
        'や replaces the usual じゃ in this regional ending. It can signal a surprised discovery or ask for agreement.')),
    (r'(?<=持っ)とる(?=の)', speech('Older or regional speech', 'ている',
        '持っておる contracts to 持っとる. It describes what someone is holding or has with them.')),
    (r'じゃね(?=[?？])', speech(casual, 'じゃない？',
        'The rising question shortens じゃない to じゃね. It often asks for agreement or makes a casual suggestion.')),
    (r'っけ(?=$|[?？。⋯…])', speech('Trying to remember', '…でしたか？',
        'This ending asks for a reminder or shows the speaker trying to recall something. In English it can sound like “what was it again?”')),
    (r'(?<=コイツ)んち|(?<=こいつ)んち|(?<=君)んち|(?<=キミ)んち|(?<=あいつ)んち|(?<=オレ)んち|(?<=俺)んち', speech(casual, 'の家（のうち）',
        'のうち runs together as んち. The person before it is the one whose home is meant. For example, 君んち means “your place.”')),
    (r'わーってる|わかってん(?=だ)', speech(casual, '分かっている',
        'The speaker compresses わかっている in fast speech. With よ it often sounds like an impatient “I know already.”')),
    (r'(?<![ぁ-ん])つか、', speech(casual, 'というか、',
        'The speaker cuts というか down to つか to change direction or bring up a new thought, like “actually…”')),
    (r'言や(?=いい)', speech(casual, '言えば',
        'The conditional 言えば is compressed into 言や. With いい it means “you could just say it.”')),
    (r'(?<![ぁ-ん])いんの(?=[かよ?？])', speech(casual, 'いるの',
        'The る in いる changes to ん before の. This asks if someone is there or if there is such a person.')),
    (r'すっか(?=[?？。!！])', speech(casual, 'するか',
        'The る in する becomes a brief stop before か. This can be a casual invitation, like “shall we?”')),
    (r'そりゃ', speech(casual, 'それは',
        'れ and the topic particle は run together in speech. At the start of a reaction this can sound like “well, of course…”')),
    (r'こりゃ', speech(casual, 'これは',
        'れ and the topic particle は run together. This often introduces a surprised reaction to something close at hand.')),
    (r'しゃー(?:ない|ね[えーぇ])', speech('Colloquial phrase', '仕方がない',
        'A clipped expression for “it can’t be helped.” The ねえ version sounds blunter.')),
    (r'っつ(?:ー|う)?の(?=[。⋯…!！]|$)', speech('Emphatic contraction', 'って言うの',
        'At the end of a line this restates a point with force, like “I’m telling you!” The speaker may be frustrated.')),
    (r'わかんね[えぇー]|分かんね[えぇー]', speech(rough, '分からない',
        'The ら before ない turns into ん and the final あい becomes a long え. This is a blunt “I don’t know” or “I don’t get it.”')),
    (r'(?<=事)とか(?=ね[えぇー]の)', speech('Leaving the list open', 'など',
        'The speaker is asking for an example. とか keeps the question open to anything along those lines.')),
    (r'(?<=話し)ていい|(?<=帰っ)ていい', speech(casual, 'てもいい',
        'Conversation often drops も from てもいい. The question checks whether it is okay to do the action.')),
    (r'(?<=つれ)ね[えぇー]', speech(rough, 'ない',
        'つれない describes someone acting cold or distant. The speaker stretches the final あい into an え sound.')),
    (r'(?<=ついてく)で(?=[!！])', speech('Kansai-style emphasis', 'よ',
        'At the end of this statement, で adds emphasis. The speaker is making a confident promise.')),
    (r'^みでろ(?=、俺はロック)', speech(regional, '見てろ → 見ていろ',
        'The speaker voices て as で. The underlying expression is a forceful “just watch!”')),
    (r'(?<=ウソ)くせ[えぇー]+', speech(rough, 'くさい',
        'くさい can mean something seems suspiciously like the noun before it. Here the あい sounds like a long え.')),
    (r'やねん(?=$|[。!?！？、⋯…])', speech('Kansai-style emphasis', 'なんだ',
        'や works like だ, and ねん adds an explanatory or emphatic tone. In a retort like 誰が…やねん, the speaker is pushing back, roughly “Who are you calling…?”')),
    (r'やで(?=$|[。!?！？、⋯…])', speech('Kansai-style ending', 'だよ',
        'や is the regional counterpart of だ. Final で stresses what the speaker is telling the listener, much like よ.')),
    (r'ほんま|ホンマ', speech('Kansai-style word', '本当・本当に',
        'This means “really” or “truly.” It is common in western Japan and also appears in playful imitations.')),
    (r'アカン(?=$|[。!?！？、⋯…])', speech('Kansai-style word', 'だめ・いけない',
        'This can mean “no good” or “that won’t do.” After a negative condition it can express an obligation.')),
    (r'だべや(?=$|[。!?！？、⋯…])', speech(regional, 'だろう・だよ',
        'べ can express a guess or seek agreement in parts of northern and eastern Japan. The extra や gives this line a strongly regional sound.')),
    (r'(?<=田舎)さ(?=来)', speech(regional, 'に・へ',
        'This use of さ marks a destination in some northern varieties. Here it points to the countryside as the place something comes to.')),
    (r'じゃろう?', speech('Older or regional speech', 'だろう',
        'This can express a guess or ask for agreement. Fiction often uses it to suggest an older speaker. It also occurs in regional Japanese.')),
    (r'でござる', speech(stylized, 'です',
        'An old-fashioned polite way to finish a statement. It can sound theatrical or evoke a samurai in modern dialogue.')),
    (r'ワガハイ|吾輩', speech(stylized, '私',
        'A grand, old-fashioned “I.” It can sound self-important or comical. The katakana spelling ワガハイ makes the speaking style stand out.')),
    (r'(?<![ァ-ヶ])ワシ(?=[はものがをにとでだ、。!?！？⋯]|$)', speech(stylized, '私',
        'A first-person pronoun associated with some regional varieties. Fiction also uses it to suggest an older speaker.')),
    (r'(?<=[だたるいくすねよんか])ホ[ー~～]*(?=$|[。!?！？、⋯…])', speech(stylized, 'Omit the final ホ',
        'This playful repeated sound is a character’s verbal habit. Read the clause before it to get the grammar.')),
    (r'ニャ[ー~～]*(?=$|[。!?！？、⋯…])', speech(stylized, 'Omit the final ニャ',
        'This ending imitates a cat’s meow. It gives the line a feline voice without adding a new grammatical meaning.')),
    (r'ふざけんな|フザけんな', speech(rough, 'ふざけるな',
        'The る before な turns into ん. Literally “don’t fool around,” this often means “give me a break!” or “cut it out!”')),
    (r'すんな(?=[よぞって。!?！？、⋯…]|$)', speech(rough, 'するな',
        'する + な is a direct “don’t do it.” In quick speech the る becomes ん before な.')),
    (r'てんじゃね[えぇー]+(?=$|[よぞ!！。])', speech(rough, 'ているんじゃない',
        'This compresses ている + の + じゃない. Said sharply to someone, it often functions as “stop doing that!”')),
    (r'じゃね[えぇー]+', speech(rough, 'じゃない',
        'The あい sound of ない becomes a long え. Depending on tone, this can deny something or challenge the listener with “isn’t it?”')),
    (r'すげ[えぇー]+|スゲ[エェえぇー]+', speech('Slang pronunciation', 'すごい',
        'The ending おい becomes a long え sound. It means “amazing” or intensifies what follows, like “really.”')),
    (r'やべ[えぇー]+|ヤベ[エェえぇー]+', speech('Slang pronunciation', 'やばい',
        'The あい sound turns into a long え. The reaction can mean “oh no,” “that’s intense,” or “awesome,” depending on the situation.')),
    (r'うぜ[ぇえー]+|ウゼ[ェエぇえー]+', speech(rough, 'うざい',
        'The ending あい becomes a long え. A blunt way to say someone or something is annoying.')),
    (r'だり[ぃいー]+|ダリ[ィイー]+', speech('Slang pronunciation', 'だるい',
        'The ending るい contracts to a long り sound. This suggests feeling sluggish or finding something a chore.')),
    (r'めんどくせ[えぇー]+|メンドくせ[えぇー]+|メンドクセ[ェエー]+', speech(rough, '面倒くさい',
        'The long vowel in めんどう shortens and さい becomes せえ. A casual complaint that something is a hassle.')),
    (r'テメ[エェえぇー]+|てめ[えぇー]+', speech(rough, 'お前・あなた',
        'An aggressive way of addressing someone as “you.” It can sound deliberately insulting.')),
    (r'オメ[エェー]+|おめ[えぇー]+', speech(rough, 'お前',
        'The vowels of おまえ run together. This is a very familiar or confrontational “you,” depending on the relationship.')),
    (r'(?:っ?つ[ぅうー]|っつ)か|とゆーか', speech(casual, 'というか',
        'The speaker is rephrasing, correcting themselves, or changing tack, much like “or rather…” or “I mean…”')),
    (r'っつ[うーぅ]', speech(casual, 'という',
        'A compressed way of quoting or naming something. The small っ marks a short closure before the つ sound.')),
    (r'なくちゃ', speech(casual, 'なくては',
        'ては contracts to ちゃ. If the sentence ends here, an unspoken いけない often turns it into “I have to…”')),
    (r'(?<![い一])っしょ(?=[。!?！？、⋯…]|$)|(?<=いい)っしょ(?=[。!?！？、⋯…]|$)', speech(casual, 'でしょう',
        'A clipped way to check agreement or suggest that something is obvious, like “right?”')),
    (r'(?<=し)とる(?=[よかね。!?！？、⋯…]|$)|(?<=言っ)とる|(?<=揉め)とる', speech('Older or regional speech', 'ている',
        'ておる contracts to とる. It describes an ongoing action or state and can suggest a regional or older speaking style.')),
    (r'てんだ(?=[よぞねっ。!?！？、⋯…]|$)', speech(casual, 'ているんだ',
        'The い and る drop out in fast speech. The remaining んだ adds explanation or emphasis to the ongoing action.')),
    (r'てんの(?=[かよね。!?！？、⋯…]|$)', speech(casual, 'ているの',
        'ている becomes てる, then る sounds like ん before の. This is common in casual questions about what someone is doing.')),
    (r'(?<=エンリョし)て[えぇー]+(?=[。!?！？、⋯…]|$)', speech(rough, 'たい',
        'In this pronunciation of したい, the final あい becomes a long え. It expresses a desire to do something.')),
    (r'(?<![ァ-ヶ])マジ(?=[でかすなだっ!！?？。、⋯]|$)', speech('Slang', '本当・本気',
        'A casual way to say “seriously” or “for real.” A rising tone can turn it into a surprised question.')),
]
spoken = [(re.compile(pattern),key) for pattern,key in speech_patterns]
negative_sound = speech(rough, 'ない', 'The vowels あい merge into a long え, written ねえ, ねぇ or ねー. The verb still has a negative meaning.')
short_negative = speech('Conversational negative', 'ない', 'This ん negates the verb, as in 知らん → 知らない. It occurs in informal and regional speech. The ん in explanatory んだ works differently.')
older_negative = speech('Literary negative', 'ない', 'ぬ negates the verb. It sounds literary, old-fashioned, or deliberately dramatic in conversation.')
older_existence = speech('Older or regional speech', 'いる', 'おる can express the same idea of being present as いる. It also appears in humble language or after て to describe a continuing state.')
short_copula = speech('Older or regional speech', 'だ', 'This sentence-ending じゃ works like だ. It often gives fictional speakers an older voice and also occurs in regional speech.')
short_ending = speech(casual, 'です', 'っす is a clipped, informal version of です. It signals some politeness while keeping a casual tone.')
short_prohibition = speech(rough, 'るな', 'The る of the verb can become ん before the negative command な. This is a blunt “don’t…”')
old_condition = speech('Literary condition', 'なければ', 'ね is the conditional stem of the old negative ず. With ば it means “if … does not,” often leading into an obligation.')
speech_forms = {
    'てる': ('ている', 'The い drops out in conversation. This can describe an ongoing action, a habit, or a continuing state.'),
    'でる': ('でいる', 'After a voiced て-form, でいる can lose the い in speech. It describes an ongoing action or resulting state.'),
    'てた': ('ていた', 'The missing い makes the past form of ている shorter. It means “was doing” or describes an earlier state.'),
    'でた': ('でいた', 'The い disappears in speech. It describes an action in progress or a state in the past.'),
    'てない': ('ていない', 'The い drops out. This can mean “isn’t doing” or “hasn’t done.”'),
    'でない': ('でいない', 'The い drops out after the voiced て-form. The ongoing action or state is negated.'),
    'ちゃう': ('てしまう', 'てしまう contracts to ちゃう. It can suggest finishing the action or doing it unintentionally.'),
    'じゃう': ('でしまう', 'After the voiced て-form, でしまう becomes じゃう. It can imply completion or an unintended result.'),
    'ちゃった': ('てしまった', 'A casual past form. The speaker has finished doing something or ended up doing it, sometimes with regret.'),
    'じゃった': ('でしまった', 'The voiced version of ちゃった. It describes a completed action, sometimes with surprise or regret.'),
    'ちまう': ('てしまう', 'A rougher-sounding contraction than ちゃう. It can convey completion or an unintended result.'),
    'じまう': ('でしまう', 'A blunt contraction of でしまう, often conveying completion or an unintended result.'),
    'ちまった': ('てしまった', 'A blunt past form that often amounts to “I went and did it” or “it ended up happening.”'),
    'じまった': ('でしまった', 'This is the voiced counterpart of ちまった, used for a completed action or unintended outcome.'),
    'とく': ('ておく', 'The vowels run together in speech. The action is done in preparation, or its result is left in place.'),
    'どく': ('でおく', 'The voiced counterpart of とく. It describes doing something ahead of time or leaving it done.'),
    'といて': ('ておいて', 'A shortened ておく in its linking form. At the end of a sentence it can ask someone to take care of something in advance.'),
    'どいて': ('でおいて', 'The voiced form of といて. Often a request to do something in advance or leave it done.'),
    'ときゃ': ('ておけば', 'The conditional ておけば contracts in speech. It means “if you do it in advance…”'),
    'といた': ('ておいた', 'A shortened past form meaning that someone took care of the action ahead of time.'),
    'てく': ('ていく', 'The い drops out. The action can continue from now on or move away from the speaker.'),
    'あんの': ('あるの', 'The る in ある can sound like ん before の. It still expresses existence or possession.'),
    'すんの': ('するの', 'The る in する sounds like ん before の. This is common in informal questions.'),
}
speech_ids = {form:speech(casual,*value) for form,value in speech_forms.items()}
speech_lemmas = {'てる','でる','ちゃう','じゃう','とく','どく','ちまう','じまう','てく'}


def speech_notes(text, words, features, spans):
    points = []

    def insert(start,end,key):
        if any(a < end and b > start for a,b,_ in points):
            return
        points.append([start,end,key])

    for pattern,key in spoken:
        for match in pattern.finditer(text):
            insert(match.start(),match.end(),key)
    for i,(start,end) in enumerate(spans):
        word = words[i]
        f = features[i]
        following = text[end:]
        if (f.lemma in speech_lemmas and f.pos1 == '助動詞') or (word in {'あん','すん'} and following.startswith('の')):
            for form in (word+following[:2],word+following[:1],word):
                if form in speech_ids:
                    insert(start,start+len(form),speech_ids[form])
                    break
        elif f.lemma in {'ない','無い'} and re.fullmatch('ね[えぇー]+',word):
            insert(start,end,negative_sound)
        elif f.lemma == 'ず' and word == 'ん' and i and features[i-1].lemma != 'ます' and not following.startswith('な'):
            insert(start,end,short_negative)
        elif f.lemma == 'ず' and word == 'ぬ':
            insert(start,end,older_negative)
        elif f.lemma == 'ず' and word == 'ね' and following.startswith('ば'):
            insert(start,end+1,old_condition)
        elif following.startswith('な') and word.endswith('ん') and i+1<len(words) and features[i+1].pos2=='終助詞':
            if (f.lemma=='ず' and i and (features[i-1].orthBase or '').endswith('る')) or (f.pos1=='動詞' and (f.orthBase or '').endswith('る')):
                insert(end-1,end+1,short_prohibition)
        elif f.lemma == '居る' and word == 'おる':
            insert(start,end,older_existence)
        elif f.lemma == 'だ' and word == 'じゃ' and (not following or following[0] in '。！？!?⋯…'):
            insert(start,end,short_copula)
        elif word == 'っす' and f.lemma == 'です':
            insert(start,end,short_ending)
    return points


def analyze(text):
    tokens = list(tagger(text))
    spans = []
    cursor = 0
    for token in tokens:
        start = text.index(token.surface, cursor)
        cursor = start + len(token.surface)
        spans.append((start, cursor))
    notes = []
    length = len(tokens)
    words = [token.surface for token in tokens]
    features = [token.feature for token in tokens]
    last = length
    while last and features[last-1].pos1 in {'補助記号', '記号', '空白'}:
        last -= 1

    def add(i, end, key, include_base=False):
        note = [spans[i][0], spans[end-1][1], key]
        if include_base:
            base = features[i].orthBase
            if base and base != text[note[0]:note[1]]:
                note.append(base)
        notes.append(note)

    def expression(i):
        form = ''
        best = None
        first = features[i]
        for end in range(i+1, length+1):
            if end > i+1 and spans[end-2][1] != spans[end-1][0]:
                break
            form += words[end-1]
            if form not in prefixes:
                break
            if form not in phrases:
                continue
            key = phrases[form]
            if form in {'いない', 'いません'} and first.lemma != '居る':
                continue
            if form.startswith(('て', 'で')) and form not in {'でした','でしょう','でしょ','ではない'}:
                if first.pos2 != '接続助詞':
                    continue
            if form in {'かな','かしら','よね','よな'} and end < last and features[end].pos1 != '補助記号':
                continue
            if form in {'んだ','んです','んですが','んだけど','んだよ','のだ','のか','んじゃない'}:
                if first.pos1 != '助詞' or first.lemma != 'の':
                    continue
            if form in {'ので','のに'} and first.pos2 == '格助詞':
                continue
            if form in {'とか','から','けど','けれど','けれども'} and first.pos1 not in {'助詞','接続詞'}:
                continue
            if form in {'たら','だら','なら','なきゃ','だった'} and first.pos1 not in {'助動詞','形容詞','助詞'}:
                continue
            if form in {'ました','ません','ませんでした','ましょう','でした','だろ','だろう','でしょう'} and first.pos1 != '助動詞':
                continue
            if form == 'として' and (not i or features[i-1].pos1 not in nouns):
                continue
            if form == 'ながら' and (not i or features[i-1].pos1 != '動詞'):
                continue
            if form == 'ここって' and not text.startswith('何', spans[end-1][1]):
                continue
            if form == 'とか':
                if text.startswith('お店の人とかいない', max(0, spans[i][0]-4)):
                    key = shop_example
                elif end < length and features[end].lemma in {'言う', '聞く', '思う'}:
                    key = reported
                elif i and features[i-1].pos1 in nouns:
                    key = noun_example
            if form in {'けど','けれど','けれども'} and end >= last:
                key = but
                if 'お店の人とかいない' in text:
                    key = shop_but
            if form == 'から' and (first.pos2 == '接続助詞' or text[:spans[i][0]].endswith(('くせー','くせぇ','くせえ'))):
                key = reason
            best = end, key
        return best

    i = 0
    while i < length:
        f = features[i]
        word = words[i]
        phrase = expression(i)
        if phrase:
            end, key = phrase
            add(i, end, key)
            i = end
            continue
        prev = None
        following = None
        if i:
            prev = features[i-1]
        if i+1 < length:
            following = features[i+1]
        key = None
        start = i
        if f.pos1 == '助詞':
            key = particles.get(word)
            if word == 'が' and following and following.lemma == '好き':
                key = like
            elif word == 'が' and f.pos2 == '接続助詞':
                key = contrast
            elif word == 'と' and prev and (prev.cForm or '').startswith('意志推量形') and following and following.lemma=='為る':
                key = attempt
            elif word == 'と' and prev and prev.pos1=='副詞':
                key = quoted_adverb
            elif word == 'と' and f.pos2 == '接続助詞':
                key = if_then
            elif word in {'と','って'} and following and following.lemma in {'言う','思う','聞く','考える','書く'}:
                key = quote
            elif word == 'って' and prev and prev.pos1 in nouns and re.search('[?？]', text):
                key = topic
            elif word in {'の','ん'} and f.pos2 == '準体助詞':
                key = nominal
                if i+1 >= last:
                    key = final_no
            elif word == 'の' and f.pos2 == '終助詞':
                key = final_no
            elif word == 'か' and i+1 >= last:
                key = question
            elif word == 'な' and prev and prev.pos1 == '動詞' and '終止形' in (prev.cForm or ''):
                key = prohibit
            elif word == 'で' and f.pos2 == '接続助詞':
                key = particles['て']
            if key == particles['て'] and i+1 == last:
                key = direct
            if key is not None and prev and prev.pos1 in nouns and word in {'を','に','が','の','は','も','へ','で','って','と','から','より','だけ','しか','まで'}:
                start = i-1
        elif f.pos1 == '助動詞':
            key = auxiliaries.get(f.lemma)
            if f.lemma == 'だ' and word == 'に':
                key = adverb
                if prev and prev.pos1 in nouns:
                    start = i-1
            elif f.lemma == 'だ' and word == 'な':
                key = adjective
                if following and following.lemma=='の':
                    key = before_no
            elif f.lemma == 'だ' and word == 'で':
                key = link
            elif f.lemma == 'だ' and word in {'だっ','なっ','じゃ'}:
                key = None
            elif f.lemma in {'てる','でる'}:
                key = progressive
            elif f.lemma in {'せる','させる'} and not prev and following and following.pos1 == '補助記号':
                key = None
            elif f.lemma == 'だ' and word.startswith('だろ'):
                key = phrases['だろう']
            if prev and prev.pos1 in {'動詞','形容詞'}:
                start = i-1
        elif word == '何' and i+1 == last:
            key = relative_question
        elif f.lemma == 'そう-様態':
            key = opinion
        elif f.pos1 in {'形容詞','動詞'}:
            form = f.cForm or ''
            if f.lemma == '無い' and word == 'ない':
                key = negative_exist
                if prev and prev.pos1=='形容詞' and words[i-1].endswith('く'):
                    key = negative_adjective
                    start = i-1
            elif form.startswith('命令形'):
                key = command
            elif form.startswith('意志推量形'):
                key = volition
            elif f.lemma == '過ぎる' and prev and prev.pos1 in {'形容詞','動詞'}:
                key = too_much
                start = i-1
            elif form.startswith('連体形') and following and following.pos1 == '名詞':
                key = noun_clause
            elif f.lemma == '為る' and prev and prev.pos3 == 'サ変可能' and word == 'する':
                key = doing
                start = i-1
            elif i+1 == last and form.startswith(('終止形','連体形')):
                key = plain_verb
                if f.pos1 == '形容詞':
                    key = plain_adj
        if key is not None:
            add(start, i+1, key, features[start].pos1 in {'動詞','形容詞'})
        i += 1

    if re.search('[?？]',text) and not any(note[2] in {question,here,topic,relative_question,phrases['のか'],phrases['かな']} for note in notes):
        mark = re.search('[?？]+',text)
        notes.append([mark.start(),mark.end(),question])
    spoken_points = speech_notes(text,words,features,spans)
    if spoken_points:
        # Keep unrelated particles in the same sentence, including ones after a pronoun.
        notes = [note for note in notes if not any(a < note[1] <= b for a,b,_ in spoken_points)]
        notes.extend(spoken_points)
        notes.sort(key=lambda note:note[0])
    if not notes:
        key = fragment
        content = [f for f in features if f.pos1 not in {'記号','補助記号','空白'}]
        if not japanese.search(text) and re.fullmatch(r'[\s。…⋯!?！？、.ー―「」]+',text):
            key = ellipsis
        elif content and content[0].pos1 == '感動詞':
            key = reaction
        elif content and content[0].pos1 == '副詞' and len(content)==1:
            key = short_adverb
        elif content and content[-1].pos1 == '連体詞':
            key = short_attributive
        elif content and all(f.pos1 in nouns | {'接頭辞'} for f in content):
            key = plain_noun
        elif text.endswith(('ー。','ー!','~!','~。')):
            key = extension
        elif text.endswith(('…','⋯','...')):
            key = interrupted
        notes.append([0,len(text),key])
    return notes


@lru_cache(maxsize=50000)
def sentence_notes(text):
    result = []
    for part in sentence_pattern.finditer(text):
        sentence = part.group()
        if not sentence.strip():
            continue
        notes = analyze(sentence)
        result.append([part.start(),part.end(),notes])
    return result


def encode(value):
    raw = json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()
    return base64.b64encode(gzip.compress(raw,compresslevel=6,mtime=0)).decode()


def write_pack(output, name, value):
    data = encode(value)
    (output / (name+'.js')).write_text(
        'window.readerGrammar["'+name+'"]="'+data+'";\n',encoding='utf8')


def build(reader, output):
    source = reader.read_text(encoding='utf-8-sig')
    output.mkdir(exist_ok=True,parents=True)
    casino = re.search(r'<template id="casinoScenes">(.*?)</template>',source,re.S)[1]
    doc = html.fragment_fromstring(casino,create_parent=True)
    prologue = []
    for line in doc.xpath('.//*[@class="ja"]'):
        for reading in list(line.iterdescendants('rt')):
            reading.drop_tree()
        prologue.append(sentence_notes(line.text_content()))
    write_pack(output,'casino',prologue)
    final_part = int(re.findall(r'id="part(\d+)">',source)[-1])
    for number, encoded in re.findall(r'id="part(\d+)">([A-Za-z0-9+/=]+)</script>',source):
        rows = json.loads(gzip.decompress(base64.b64decode(encoded)))
        part = int(number)
        if part % 10 == 0:
            packs = {}
        for i,row in enumerate(rows):
            if not row or not row[1]:
                continue
            text = ruby_pattern.sub(r'\1',row[1])
            notes = sentence_notes(text)
            if not notes:
                continue
            packs[(part%10)*1000+i] = notes
            counts['rows'] += 1
            counts['sentences'] += len(notes)
            for start,end,points in notes:
                for a,b,key,*base in points:
                    assert 0 <= a < b <= end-start and isinstance(key,int), (text,points)
                    counts[rules[key][0]] += 1
        if part%10 == 9 or part == final_part:
            write_pack(output,str(part//10),packs)
    write_pack(output,'rules',rules)
    print('rules',len(rules),'prologue',len(prologue),'bytes',sum(p.stat().st_size for p in output.glob('*.js')))
    print(counts.most_common(22))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reader',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    build(args.reader,args.output)
