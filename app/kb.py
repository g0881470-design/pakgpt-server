"""Knowledge retrieval — PakGPT server (design §3.6).

The bundled KB is the on-device KB extracted from PakGptApi.java
(2,596 unique entries; tools/extract_kb.py reproduces it). Retrieval
here fixes the on-device bug (design R2): NO single-keyword matching.
An entry only wins when its WHOLE trigger overlaps the question —
token-overlap scoring with stopword removal and a minimum threshold.
One best entry wins; the answer is that entry's text, verbatim — never
an echo-heading, never stitched unrelated facts.

Confidence: "verified" only for an exact/near-exact trigger match;
"partial" for a strong overlap; below threshold => no entry at all
(the pipeline then tries the second brain, then answers honestly that
it cannot verify).
"""
import json
import os
import re
import time

from . import config, fuzzy


# POISON DENYLIST (owner order 2026-12-16 ~14:42 PKT): normalised
# questions whose learned answers were TikTok/song dumps served
# live as verified facts — "Acha q nahii hy" -> "Nahii on TikTok |
# 87M Likes." and "Main bhii theek hoon" -> "Theek Hoon Main meri
# life par based hai." They can never be learned again:
# add_learned_entry refuses them even if a future caller skips the
# learner guards (e.g. a harvested repo additions file re-adding
# them at load time), and learn.purge_poison_denylist() removes
# them everywhere at startup.
POISON_DENYLIST = ("acha q nahii hy", "main bhii theek hoon",
                    # 2026-12-16 ~17:00 PKT: "mera favourite khana kya
                    # hai?" — a memory-recall question the learner
                    # queued and "verified" as a verbatim YouTube
                    # dump (Hindi food-essay titles). A recall
                    # question has no fact to learn; the dump must
                    # never be served or re-learned. Startup purge
                    # (learn.purge_poison_denylist) removes it.
                    "mera favourite khana kya hai?")


_STOPWORDS = {
    "what", "who", "which", "when", "where", "how", "why", "is", "are",
    "was", "were", "the", "a", "an", "of", "in", "on", "to", "for",
    "tell", "me", "about", "please", "batao", "kya", "hai", "hain",
    "ka", "ki", "ke", "kis", "ko", "se", "aur", "yeh", "ye", "wo",
    "is", "it", "its", "does", "do", "did", "can", "you", "your",
    "mujhe", "bata", "do", "zara", "karo",
    "kaun", "sa", "si", "konsa", "kaunsa", "kaunsi",
    "kahan", "kab", "kaise", "kitna", "kitne", "kitni",
    "aoa", "bhai", "jan",
    # FC-100 (2026-12-14): greeting/address particles are never the
    # topic of a KB entry — "aoa bhai, K2 kahan hai?" carried {aoa,
    # bhai, k2}, so the K2 entry scored coverage 1/3 < 0.4 and the
    # question dead-ended. Verified 0 live-KB triggers depend on
    # "aoa"/"bhai"/"jan". "salam" is DELIBERATELY NOT here: the
    # Abdus Salam entries need it as a content word.
    # FC-069 (2026-12-14): "kitni" was the ONLY "how much/many" form
    # missing here — it survived as a content token and inflated wrong
    # entries' topic overlap. "much"/"many" are question words too:
    # they dilute the 0.4 coverage guard ("K2 kitna uncha hai?" ->
    # {k2, much, tallest}) without ever being the topic.
    # Round 2: Roman Urdu question words are stopwords too — "kaun
    # sa" IS "which", "kab" IS "when", "kahan" IS "where", "kaise"
    # IS "how", "kitna/kitne" IS "how much/many". Without them a
    # translated Roman question carries junk tokens ('kaun', 'sa')
    # that break the 0.4 coverage guard, so a 2-token trigger like
    # 'tallest mountain' could never win ('duniya ka sab se uncha
    # pahar' -> 2/6 = 0.33 < 0.4 -> no match -> 'I don't know').
    # Added after confusion probes: "and" was a content token, so the
    # translation entry "and" -> "aur" won as a "verified" answer for
    # "And what about Mars?". These must never be content words.
    "and", "or", "with", "by", "from", "as", "at", "but", "so", "if",
    "then", "than", "am", "be", "been", "being", "have", "has", "had",
    "will", "would", "should", "could", "may", "might", "shall",
    "not", "no", "there", "here", "i", "we", "he", "she", "they",
    "his", "her", "their", "our", "my", "this", "that", "vs", "more",
    "much", "many",  # question words ("how much/many") — never the topic
    "most",  # quantifier, never a content word ("sab se bara" -> "most largest")
}

_KB = None
_DICT = None  # single-word translation pairs, kept OUT of general QA
_VOCAB_INDEX = None  # (first letter, length) -> trigger tokens, for fuzzy match

# (selflearn3.1) True when the startup KB load could not read the
# Firestore `kb` collection (free 50k/day read quota spent) — the
# live KB is bundled-only until maybe_refresh_firestore_entries()
# recovers it. The 08:39 20 Dec restart loaded exactly this way and
# served the wrong Hamlet fallback for Midnight's Children until
# the next restart; the refresh closes that gap with no restart.
_KB_FIRESTORE_FAILED = False
_KB_FIRESTORE_LAST_TRY = 0.0

# Superlative adjectives and generic scope words — they describe HOW
# big/first something is, not WHAT it is. "largest" matches every
# "largest X in the world" entry equally, so it must never decide
# which entry wins: the TOPIC noun decides (volcano fix case
# 2026-12-14 — "What is the largest volcano in the world?" came back
# as Russia, because "largest" + "world" tied the country entry while
# the topic noun "volcano" matched nothing strongly). A candidate
# that shares NO topic token with the question is skipped whenever
# the question HAS a topic noun; ties are broken by topic overlap
# first, then score, then trigger length.
_SUPERLATIVES = {
    "largest", "biggest", "tallest", "longest", "shortest", "smallest",
    "highest", "lowest", "deepest", "shallowest", "oldest", "newest",
    "best", "worst", "fastest", "slowest", "heaviest", "lightest",
    "richest", "poorest", "first", "last", "greatest", "widest",
    "narrowest", "strongest", "weakest", "most", "least",
    # FC-069 (2026-12-14): the Roman forms of the same adjectives.
    # "unchi"/"unchai" in a Roman trigger counted as a TOPIC token, so
    # the Kilimanjaro Roman entry beat the Everest entry on generic
    # words. They describe HOW big, not WHAT it is — in either language.
    "uncha", "unchi", "unchai", "bara", "bari", "lambi", "lamba",
    "chhota", "chhoti",
}
_SCOPE_WORDS = {"world", "earth"}  # generic scope, not a topic noun

# Generic question-phrase words (discipline 2026-12-15): "kis kaam
# aata/aati hai?" = "what is it used for?" — the phrase says HOW the
# question is asked, not WHAT it is about. The Pythagoras trigger
# "pythagoras theorem what is and ye kis kaam aata is" won "Zantac
# tablet kis kaam aati hai?" on the shared words {kaam, aata} alone
# (0.5 score, 0.5 coverage — all guards passed). A candidate sharing
# ONLY question-phrase words with the question must never win it.
_QUESTION_PHRASE = {
    "kaam", "aata", "aati", "aate", "hota", "hoti", "hote",
    "hoga", "hogi", "honge", "karta", "karti", "karte",
    "jata", "jati", "jate", "lagta", "lagti", "lagte",
    # Forms of "to be" (2026-12-15): "tha/thay" are verbs, not
    # topic nouns. Without this, "Quaid-e-Azam kaun thay?" matched
    # the "asal naam" entry on topic_overlap 3 (quaid+azam+tha)
    # and beat the biography entry (overlap 2, phrase match 1,
    # score 1.0) — FL-01 Q68/Q69 regression.
    "tha", "thay", "thi", "the", "hai", "hain",
}


# Generic question-pattern words (2026-12-16, live-research hijack):
# they say HOW the question is asked, not WHAT it is about.
# "Who wrote the novel 'The Shadow of the Wind'?" shares ONLY
# {wrote, novel} with the learned entry "who wrote the novel
# 'The Name of the Rose'" — without a subject guard that entry
# won on score 0.5 and the wrong book was answered confidently.
# Pattern words are the question-type words (authorship, creation,
# office, place, life events); the subject word (title, person,
# place, thing) must be in the overlap, or the entry must not
# match and the research path answers instead. The guard only
# fires when the question itself names a subject — "What is a
# song?" names none, so the "song" entry still matches it.
_PATTERN_WORDS = {
    "wrote", "written", "write", "writes", "writing",
    "author", "authors", "authored",
    "novel", "novels", "book", "books", "story", "stories",
    "poem", "poems", "poetry", "play", "plays", "drama",
    "song", "songs", "lyrics", "movie", "movies", "film", "films",
    "directed", "director", "directors",
    "painted", "painter", "painters", "painting", "paintings",
    "composed", "composer", "composers",
    "invented", "inventor", "inventors",
    "discovered", "discoverer", "discoverers",
    "founded", "founder", "founders",
    "created", "creator", "creators",
    "designed", "designer", "designers",
    "built", "builder", "builders",
    "sang", "singer", "singers", "sung",
    "actor", "actors", "actress", "actresses",
    "capital", "capitals", "located", "location",
    "born", "birth", "died", "death",
    "president", "presidents", "king", "queen",
    "leader", "leaders", "minister", "ministers", "prime",
    # Science / measurement — "what is the chemical symbol for X"
    # shares only {chemical, symbol} with the oxygen entry and
    # must never win a tungsten question (the subject is the
    # element, not the measurement word).
    "chemical", "symbol", "element", "atomic", "number",
    "formula", "mass", "weight", "height", "length", "width",
    "depth", "area", "volume", "speed", "temperature",
    "population", "currency",
}


def _topic_tokens(tokens: set) -> set:
    """The tokens that say WHAT the question/entry is about."""
    return {t for t in tokens if t not in _SUPERLATIVES
            and t not in _SCOPE_WORDS
            and t not in _QUESTION_PHRASE}


def load_dict() -> dict:
    """English <-> Urdu word pairs ("food" -> "Khana").

    These come from the same extracted KB, but they are a dictionary,
    not answers. They are used ONLY for explicit translation questions
    (category MULTILINGUAL) — never for general QA.
    """
    load_kb()
    return _DICT or {}


def add_learned_entry(entry: dict) -> bool:
    """Append one VERIFIED learned entry to the LIVE in-memory KB so
    a re-asked question is answered at once — no restart, no redeploy
    wait (owner order 2026-12-16 ~08:02 PKT: dobara poochhoon to
    answer milna chahiye). The entry must already be verified by the
    auto-learner (multi-source + evidence-grounded); this function
    does no verification of its own. Returns False when the trigger
    is empty or an entry with the same trigger is already live.
    The durable copy lives in Firestore `kb` (firestore_client) or
    the repo additions file (harvest) — this is only the live cache."""
    global _KB, _VOCAB_INDEX
    load_kb()
    trigger = (entry.get("trigger") or "").strip()
    if not trigger or not (entry.get("answer") or "").strip():
        return False
    key = trigger.lower()
    # POISON DENYLIST (owner order 2026-12-16 ~14:42 PKT): a
    # denylisted trigger can never be learned, whatever the
    # caller. The learner guards refuse these questions too;
    # this is the store-level enforcement point.
    if " ".join(key.split()) in POISON_DENYLIST:
        return False
    for existing in _KB:
        if (existing.get("trigger") or "").lower() == key:
            return False
    new_entry = dict(entry)
    new_entry["_tokens"] = _tokens(new_entry["trigger"])
    _KB.append(new_entry)
    if _VOCAB_INDEX is not None:
        for tok in new_entry["_tokens"]:
            _VOCAB_INDEX.setdefault((tok[0], len(tok)), set()).add(tok)
    return True


def remove_learned_entry(trigger: str) -> bool:
    """Remove a LEARNED entry (only one the auto-learner promoted)
    from the live in-memory KB, by trigger (case/space-insensitive).

    POISONED FIRST LEARN (owner order 2026-12-16 ~10:59 PKT):
    the worker learned a verbatim YouTube dump for "how were you
    made, which tool was used" — this removes it so the re-ask
    falls back to the identity table. Only entries carrying
    learned_at/learned_from are removed — a base KB entry with the
    same trigger is never touched. The durable copies are removed
    by learn.remove_learned() (Firestore `kb` + the queue); the
    in-memory removal takes effect at once, no restart. Returns
    True when at least one learned entry was removed."""
    global _KB
    load_kb()
    key = " ".join((trigger or "").strip().lower().split())
    if not key:
        return False
    before = len(_KB)
    _KB[:] = [e for e in _KB
              if not (e.get("learned_at") or e.get("learned_from"))
              or " ".join((e.get("trigger") or "")
                          .strip().lower().split()) != key]
    return len(_KB) != before


def reload_kb() -> None:
    """Drop the in-memory KB cache so the next load_kb() re-reads
    the bundled KB + server additions + Firestore `kb`. Used by
    tests and by the learner after a bulk promotion."""
    global _KB, _DICT, _VOCAB_INDEX
    _KB = None
    _DICT = None
    _VOCAB_INDEX = None


def firestore_failed() -> bool:
    """True when the last KB load could not read Firestore `kb`
    (read quota spent) — the live KB is bundled-only. Health
    reports it; the worker refreshes it (see below)."""
    return bool(_KB_FIRESTORE_FAILED)


def maybe_refresh_firestore_entries() -> int:
    """Recover Firestore KB entries a failed load missed — at most
    one retry a minute, only while the failure flag is set, no-op
    otherwise. When the read quota resets, the entries the server
    learned before this container started (Rushdie, Ammi, ...) merge
    back into the live KB with NO restart, through the same
    add_learned_entry dedup + poison-denylist as a fresh promote.
    Returns the number of entries merged. Never raises."""
    global _KB_FIRESTORE_FAILED, _KB_FIRESTORE_LAST_TRY
    if not _KB_FIRESTORE_FAILED or _KB is None:
        return 0
    if time.monotonic() - _KB_FIRESTORE_LAST_TRY < 60:
        return 0
    _KB_FIRESTORE_LAST_TRY = time.monotonic()
    try:
        from . import firestore_client
        if not firestore_client.available():
            return 0
        firestore_client.clear_read_error()
        entries = firestore_client.fetch_kb_entries()
        if firestore_client.read_error() is not None:
            return 0
        _KB_FIRESTORE_FAILED = False
        added = 0
        for entry in entries:
            if add_learned_entry(entry):
                added += 1
        return added
    except Exception:
        return 0


def _tokens(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", text.lower())
    toks = {w for w in words if w not in _STOPWORDS and len(w) > 1}
    # Rename (owner order 2026-12-16 ~12:27 PKT): the app is now
    # Pak Nexus (model Pak Nexus-1). The old name "pakgpt" and the
    # new name "pak nexus" are ONE canonical token, so every KB
    # trigger written for the old name still matches a question
    # asked with the new name, and vice versa. Without this, "who
    # created pak nexus" would miss the "who created pakgpt"
    # trigger (whole-trigger overlap) and the identity entries
    # would go silent. A lone "nexus" (a Nexus phone) is NOT
    # canonicalised — only the "pak"+"nexus" pair.
    if "pakgpt" in toks or ("pak" in toks and "nexus" in toks):
        toks.discard("pakgpt")
        toks.discard("pak")
        toks.discard("nexus")
        toks.add("paknexus")
    return toks


def load_kb() -> list:
    global _KB, _KB_FIRESTORE_FAILED
    if _KB is None:
        with open(config.KB_PATH, encoding="utf-8") as f:
            _KB = json.load(f)
        # Server additions: a small set of verified general-knowledge
        # facts the on-device KB lacks (world capitals, Pakistan basics).
        # Kept in a separate file so the extracted KB stays verbatim.
        additions_path = os.path.join(os.path.dirname(config.KB_PATH),
                                      "kb_server_additions.json")
        try:
            with open(additions_path, encoding="utf-8") as f:
                additions = json.load(f)
        except FileNotFoundError:
            additions = []
        seen = {e["trigger"].lower() for e in _KB}
        for entry in additions:
            key = entry["trigger"].lower()
            if key not in seen:
                seen.add(key)
                _KB.append(entry)
            elif entry.get("answer_ur_latn") or entry.get("override"):
                # FC-069 (2026-12-14): variant-only addition — the
                # bundled entry exists but has no Roman Urdu answer
                # (Kilimanjaro/Nanga Parbat/Everest/K2 height entries
                # match no render_kb_answer template, so Roman Urdu
                # questions leaked English). Merge the variant into
                # the bundled entry instead of skipping it.
                # E3 (2026-12-14): an addition may also carry
                # "override": true to REPLACE the bundled entry's
                # answer (and/or answer_ur_latn) instead of only
                # filling a missing variant. data/kb.json is the
                # extracted on-device KB and is never edited in
                # place; the override is the explicit, opt-in way
                # to correct a bundled answer (e.g. the Everest
                # height entry lacking "Himalayas"). Without
                # "override", behaviour is unchanged.
                for existing in _KB:
                    if existing["trigger"].lower() == key:
                        if entry.get("answer_ur_latn") and (
                                not existing.get("answer_ur_latn")
                                or entry.get("override")):
                            existing["answer_ur_latn"] = \
                                entry["answer_ur_latn"]
                        if entry.get("override") and entry.get("answer"):
                            existing["answer"] = entry["answer"]
                        break
        # LIVE Firestore KB (Admin Panel + app share this collection):
        # entries the owner adds in the Admin Panel become answerable
        # by the server too. Firestore off => bundled KB only, and a
        # Firestore error must never break the bundled KB.
        # (selflearn3.1): a read failure is RECORDED, not swallowed
        # — maybe_refresh_firestore_entries() retries it.
        try:
            from . import firestore_client
            if firestore_client.available():
                firestore_client.clear_read_error()
                entries = firestore_client.fetch_kb_entries()
                if firestore_client.read_error() is not None:
                    _KB_FIRESTORE_FAILED = True
                else:
                    _KB_FIRESTORE_FAILED = False
                    for entry in entries:
                        if entry["trigger"].lower() not in seen:
                            seen.add(entry["trigger"].lower())
                            _KB.append(entry)
        except Exception:  # noqa: BLE001 - bundled KB is the fallback.
            pass
        for entry in _KB:
            entry["_tokens"] = _tokens(entry["trigger"])
        # Spelling tolerance (owner order 2026-12-13 ~20:58 PKT):
        # index trigger tokens by (first letter, length) so a typo'd
        # query token finds its vocab word in O(bucket), not O(KB).
        global _VOCAB_INDEX
        _VOCAB_INDEX = {}
        for entry in _KB:
            for tok in entry["_tokens"]:
                _VOCAB_INDEX.setdefault((tok[0], len(tok)), set()).add(tok)
        # Split off the dictionary: a single-word trigger whose answer is
        # one or two words ("and" -> "aur", "food" -> "Khana") is a word
        # translation, not a question anyone can ask. It must never win
        # as a "verified" answer (it did: "And what about Mars?" -> "aur").
        # data/kb.json stays verbatim; the split lives here, at load time.
        global _DICT
        _DICT = {}
        qa = []
        for entry in _KB:
            # Garbage artifact (Round 4 D-05/D-16): a MULTI-WORD
            # entry whose ANSWER is inside its own trigger ("tum
            # kahan ho" -> "kahan ho") is a question answering
            # itself. It matched every "tum ... ho" question ("Tum
            # ChatGPT ho ya kuch aur" came back as the bare fragment
            # "kahan ho"). Drop it at load time. Single-word entries
            # are dictionary pairs ("school" -> "School") and stay —
            # the filter must not eat them (test_health: dict_pairs
            # == 38). The JOKE / QUOTE sentinels are intentional (the
            # pipeline dispatches on them) and stay.
            _ans_norm = re.sub(r"[^a-z0-9 ]", " ",
                               entry["answer"].lower()).strip()
            _trg_norm = re.sub(r"[^a-z0-9 ]", " ",
                               entry["trigger"].lower()).strip()
            if len(entry["trigger"].split()) > 1 and _ans_norm \
                    and _ans_norm not in ("JOKE", "QUOTE") \
                    and _ans_norm in _trg_norm:
                continue
            if len(entry["trigger"].split()) == 1 \
                    and len(entry["answer"].split()) <= 2:
                _DICT[entry["trigger"].lower()] = entry["answer"]
            else:
                qa.append(entry)
        _KB = qa
    return _KB


def _search_ranked(question: str, top_n: int = 1):
    """Full ranking tuples (entry, score, confidence, topic_overlap,
    phrase_match) — the KB's own sort key. The pipeline's dual
    lookup (raw vs translated question, 2026-12-15) compares these
    keys across two searches, so a more specific translated hit
    ("where is quaid e azam buried", topic_overlap 3) beats a
    generic raw hit ("quaid e azam", topic_overlap 2) even when
    both score 1.0.

    Score = overlap(trigger tokens, question tokens) / trigger tokens,
    plus a bonus for the full trigger phrase appearing in the question.
    Two guards stop hijacks (design R2):
    - Single-token triggers: the question must be ABOUT that one thing
      (<= 4 content words), otherwise a nonsense question steals a
      "verified" answer from one stray word.
    - Multi-token triggers: the match must also cover a fair share of
      the QUESTION (overlap / question tokens >= 0.4), otherwise one
      shared word ("velocity", "quantum") in a nonsense question wins.
    """
    kb = load_kb()
    q_tokens = _tokens(question)
    q_norm = " " + re.sub(r"[^a-z0-9 ]", " ", question.lower()) + " "
    # Spelling tolerance: a typo'd query token ("captal") also counts
    # as its vocab word ("capital"). Fuzzy-only matches are capped at
    # 0.85 below, so they can never claim "verified".
    fuzzy_tokens = set()
    for qw in q_tokens:
        d = fuzzy.max_fuzzy_dist(qw)
        if d == 0:
            continue
        for length in range(len(qw) - d, len(qw) + d + 1):
            for vw in _VOCAB_INDEX.get((qw[0], length), ()):  # noqa: B905
                if vw not in q_tokens and fuzzy.close_enough(qw, vw):
                    fuzzy_tokens.add(vw)
    q_eff = q_tokens | fuzzy_tokens
    # Topic-noun weighting (volcano fix 2026-12-14): the question's
    # topic nouns, from the effective token set (fuzzy tokens count —
    # a typo'd "volcno" still means volcano).
    q_topic = _topic_tokens(q_eff)
    results = []
    for entry in kb:
        t_tokens = entry["_tokens"]
        if not t_tokens:
            continue
        overlap = len(t_tokens & q_eff)
        if overlap == 0:
            continue
        # A candidate that shares NO topic token with the question
        # cannot win it when the question HAS a topic noun: "largest
        # volcano" must never return the "largest country" entry on
        # the strength of "largest" + "world" alone.
        topic_overlap = len(_topic_tokens(t_tokens) & q_eff)
        if q_topic and topic_overlap == 0:
            continue
        # Subject guard (2026-12-16, live-research hijack): when
        # the question itself names a subject (a title, a person,
        # a place — anything beyond the question-pattern words),
        # the overlap must include at least one of those subject
        # words. "Who wrote the novel 'The Shadow of the Wind'?"
        # names {shadow, wind}; the Rose entry overlaps only on
        # the pattern words {wrote, novel} and must not win it.
        # "What is a song?" names no subject, so this guard does
        # not fire and the "song" entry still matches it. The
        # subject test uses the question's REAL tokens (q_tokens),
        # not the fuzzy set — a typo guess like "son" ~ "song"
        # is not a subject the user named.
        _q_subject = _topic_tokens(q_tokens) - _PATTERN_WORDS
        if _q_subject and not ((t_tokens & q_eff) - _PATTERN_WORDS):
            continue
        # Did this entry match ONLY through a fuzzy token?
        fuzzy_used = bool((t_tokens & fuzzy_tokens) - q_tokens)
        score = overlap / len(t_tokens)
        # Full trigger phrase present in the question: strong signal.
        # It is ALSO a sort key (below): an exact-phrase match beats a
        # token-set tie — the Roman-Urdu trigger "world of most
        # largest volcano who is" must beat the English "largest
        # volcano in the world" for the translated Roman question,
        # whose token set is identical to the English trigger's.
        phrase_match = 0
        if (" " + entry["trigger"].lower() + " ") in q_norm:
            score = min(1.0, score + 0.3)
            phrase_match = 1
        # Collapsed multi-word trigger: stopwords stripped the trigger
        # down to one token ("tell me a joke" -> {"joke"}), so a single
        # shared word scored a perfect 1.0 and the literal sentinel
        # answer "JOKE" was returned for "What about Joke economy?".
        # A one-token trigger that came from a multi-word phrase only
        # counts when the whole phrase is actually in the question —
        # OR the question has no content beyond the trigger's tokens:
        # "song kya hota hai" translates to "song what is", whose
        # tokens are exactly {song} — the question IS the trigger,
        # reworded (GANA-20, 2026-12-14). A question with extra
        # content ("What about Joke economy?" -> {joke, economy})
        # still must not steal it.
        if len(t_tokens) == 1 and len(entry["trigger"].split()) > 1:
            # FC-069 (2026-12-14): the "extra content" check must
            # ignore superlatives — they describe HOW big, not WHAT
            # it is. "K2 kitna uncha hai?" -> {k2, tallest}: "tallest"
            # is not extra content about a different thing, so the
            # 'what is k2' entry (t_tokens {k2}) must still match.
            # Without this, a single-token subject + any superlative
            # adjective dead-ends ("tallest" matches no K2 trigger).
            if ((" " + entry["trigger"].lower() + " ") not in q_norm
                    and not (q_tokens - _SUPERLATIVES) <= t_tokens):
                continue
        if len(t_tokens) == 1 and len(q_tokens) > 4:
            continue
        # Two-token triggers need BOTH words: one shared word ("economy"
        # in "Tell economy?") must not steal a "verified" answer.
        if len(t_tokens) == 2 and score < 1.0:
            continue
        if score < 0.5:
            continue
        if len(q_tokens) > 0 and overlap / len(q_tokens) < 0.4:
            continue
        # A match that only exists because of a typo is honest about
        # it: capped below "verified" (0.95), so the answer is
        # "partial" and the pipeline can say so.
        if fuzzy_used:
            score = min(score, 0.85)
        confidence = "verified" if score >= 0.95 else "partial"
        results.append((entry, round(score, 2), confidence,
                        topic_overlap, phrase_match))
    # Best topic overlap first (the topic noun decides), then the
    # exact-phrase match, then score, then the longer (more specific)
    # trigger — "pakistan economy" must beat bare "pakistan" for
    # "Pakistan economy?".
    results.sort(key=lambda r: (r[3], r[4], r[1], len(r[0]["_tokens"])),
                 reverse=True)
    return results[:top_n]


def search(question: str, top_n: int = 1):
    """Return [(entry, score, confidence)] sorted by score, or []."""
    return [(entry, score, conf)
            for entry, score, conf, _, _
            in search_ranked(question, top_n)]


def search_ranked(question: str, top_n: int = 1):
    """Full ranking tuples (entry, score, confidence, topic_overlap,
    phrase_match) — the same sort key the KB uses internally. The
    pipeline's dual lookup (raw vs translated question, 2026-12-15)
    compares these keys across two searches, so a more specific
    translated hit ("where is quaid e azam buried", topic_overlap 3)
    beats a generic raw hit ("quaid e azam", topic_overlap 2) even
    when both score 1.0."""
    return _search_ranked(question, top_n)


def lookup(question: str):
    """Best entry for the question, or None.

    YEAR RULE (live 2026-12-16): "Who won the 2026 Nobel Prize in
    Literature?" matched a Roman Urdu KB entry about Marie Curie's
    1903/1911 prizes — a year-specific question answered with
    another year's facts, in the wrong language. When the question
    names a year, a KB hit whose answer does not mention that year
    is rejected, so the question falls through to live research
    instead of a stale KB answer."""
    hits = search(question, top_n=1)
    if not hits:
        return None
    entry, score, conf = hits[0]
    years = re.findall(r"\b(?:19|20)\d{2}\b", question or "")
    if years:
        ans = (entry.get("answer") or "") if isinstance(entry, dict) else ""
        if not any(y in ans for y in years):
            return None
        # SUBJECT COMPLETENESS, year-gated (live 2026-12-16): the
        # just-learned 2026 Literature entry hijacked "Who won the
        # 2026 Nobel Peace Prize?" — the two questions share every
        # token except the category word. For a YEAR-specific
        # question, a hit must also cover every other subject word
        # of the question (trigger or answer); a missing category
        # word rejects the hit so the question is researched
        # instead. Gated on years on purpose: an ungated version
        # broke cross-language matches (a Roman Urdu question
        # whose subject word — "dafan", "paida", "boli" — is not
        # in the English entry's words), and those are rescued by
        # the pipeline's dual lookup, not by this rule.
        if isinstance(entry, dict):
            entry_tokens = set(entry.get("_tokens") or [])
            ans_tokens = set(re.findall(r"[a-z0-9]+", ans.lower()))
            q_subject = _topic_tokens(_tokens(question)) - _PATTERN_WORDS
            if q_subject and not q_subject <= (entry_tokens | ans_tokens):
                return None
    return hits[0]
