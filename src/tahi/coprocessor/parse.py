"""Controlled-English parsers for templated reasoning sets.

This is the part of the reasoning arm that a language model would otherwise do, so
its accuracy is reported on its own and never folded into the reasoner's score.
It covers two templates:

* ProofWriter (Tafjord et al. 2021): ``The cow is not big.``, ``The lion eats the
  tiger.``, ``If someone is big and they eat the cat then the cat is red.``,
  ``All red, round things are kind.``, ``Big people are young.``
* PrOntoQA (Saparov and He 2023): ``Every wumpus is a tumpus.``, ``Lempuses are not
  large.``, ``Wren is a shumpus.``, ``Prove: Wren is not large.``

It does not attempt free paraphrase (ProofWriter's NatLang sets). A sentence it does
not recognise raises `ParseError`; nothing is guessed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .logic import Atom, Rule, Theory

X = "?x"
_VARIABLE_WORDS = {"something", "someone", "it", "they", "he", "she"}
_QUANTIFIERS = {"every", "each"}
_STOP = {"is", "are", "does", "do", "and", "then", ",", "not"}
_PREFIXES = ("prove:", "true or false:", "is the following true or false?")


class ParseError(ValueError):
    pass


_IRREGULAR = {"have": "has", "has": "has", "do": "does", "does": "does"}
_PARTICLES = {"through", "into", "in", "on", "to", "with", "at", "for", "about", "over"}


def _verb_3sg(word: str) -> str:
    """One spelling per verb: ``visit``, ``visits`` -> ``visits``; ``chase`` -> ``chases``;
    ``have`` -> ``has``; ``run through`` -> ``runs through``."""
    if " " in word:
        first, rest = word.split(" ", 1)
        return f"{_verb_3sg(first)} {rest}"
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if word.endswith("es") and re.search(r"(s|sh|ch|x|z)es$", word):
        stem = word[:-2]
    elif word.endswith("s"):
        stem = word[:-1]
    else:
        stem = word
    return stem + ("es" if re.search(r"(s|sh|ch|x|z)$", stem) else "s")


def singular(noun: str) -> str:
    if noun.endswith("uses"):
        return noun[:-2]
    if re.search(r"(sh|ch|x|z)es$", noun):
        return noun[:-2]
    if noun.endswith("ies"):
        return noun[:-3] + "y"
    if noun.endswith("s") and not noun.endswith("ss"):
        return noun[:-1]
    return noun


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


@dataclass
class ParsedTheory:
    theory: Theory
    sentences: list[str]
    failures: list[tuple[str, str]] = field(default_factory=list)
    by_sentence: dict[str, Atom | Rule] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return not self.failures


class Parser:
    """Parse one theory at a time. Nouns seen in the theory are remembered so that
    ``Xs are Ys`` can tell a plural noun (``impuses``) from an adjective (``nervous``)."""

    def __init__(self, nouns: Iterable[str] = ()) -> None:
        self.nouns: set[str] = set(nouns)
        self.definite: set[str] = set()
        """Constants written with ``the`` (``the cow``), so text can be written back."""
        self.verbs: set[str] = set()
        """Verbs seen in ``<subject> <verb> the <thing>``. Needed to end a multi-word
        name: in ``the bald eagle eats the cat`` the name stops at ``eats``."""

    # -- lexicon -------------------------------------------------------------------

    def learn_nouns(self, sentences: Iterable[str]) -> None:
        for s in sentences:
            words = self._words(s)
            for i, w in enumerate(words[:-1]):
                if words[i + 1] == "the" and w not in _STOP and w not in ("if", "then"):
                    if w in _PARTICLES and i > 0 and words[i - 1] not in _STOP:
                        self.verbs.add(_verb_3sg(words[i - 1]))
                    else:
                        self.verbs.add(_verb_3sg(w))
                if w in ("a", "an"):
                    self.nouns.add(words[i + 1])
            if words and words[0] in _QUANTIFIERS and len(words) > 1:
                self.nouns.add(words[1])
            if len(words) > 2 and words[1] == "are" and words[0] not in ("all",):
                if not any(w in ("things", "people") for w in words[:2]):
                    self.nouns.add(singular(words[0]))

    # -- entry points --------------------------------------------------------------

    def theory(self, text: str | Iterable[str], world: str = "open",
               extra: Iterable[str] = ()) -> ParsedTheory:
        sentences = split_sentences(text) if isinstance(text, str) else list(text)
        self.learn_nouns([*sentences, *extra])
        facts, rules, failures, by = [], [], [], {}
        names: dict[str, str] = {}
        for i, s in enumerate(sentences):
            try:
                item = self.sentence(s)
            except ParseError as exc:
                failures.append((s, str(exc)))
                continue
            by[s] = item
            if isinstance(item, Rule):
                item = Rule(item.head, item.body, name=f"s{i + 1}")
                rules.append(item)
                names[item.name] = s
            else:
                facts.append(item)
        theory = Theory.of(facts, rules, world=world, names=names)
        return ParsedTheory(theory, sentences, failures, by)

    def query(self, text: str) -> Atom:
        s = text.strip()
        low = s.lower()
        for p in _PREFIXES:
            if low.startswith(p):
                s = s[len(p):].strip()
                break
        item = self.sentence(s)
        if not isinstance(item, Atom):
            raise ParseError(f"a query must be a single fact: {text!r}")
        return item

    def sentence(self, s: str) -> Atom | Rule:
        words = self._words(s)
        if not words:
            raise ParseError("empty sentence")
        if words[0] == "if":
            return self._if_rule(words, s)
        if words[0] == "all" or (len(words) > 2 and words[1] in ("things", "people")) \
                or ("things" in words[:5] or "people" in words[:5]) and "are" in words:
            return self._group_rule(words, s)
        if words[0] in _QUANTIFIERS:
            noun = words[1]
            body = Atom(noun, (X,))
            head = self._predicate(words[2:], X, s)
            return Rule(head, (body,))
        if len(words) > 2 and words[1] == "are":
            noun = singular(words[0])
            self.nouns.add(noun)
            head = self._plural_predicate(words[2:], s)
            return Rule(head, (Atom(noun, (X,)),))
        atoms = self._clause(words, None, s)
        if len(atoms) != 1:
            raise ParseError(f"a fact must state one thing: {s!r}")
        atom = atoms[0]
        if not atom.ground:
            raise ParseError(f"a fact cannot mention something unnamed: {s!r}")
        return atom

    # -- pieces --------------------------------------------------------------------

    @staticmethod
    def _words(s: str) -> list[str]:
        s = s.strip().rstrip(".!?").replace(",", " , ")
        return [w.lower() for w in s.split()]

    def _if_rule(self, words: list[str], s: str) -> Rule:
        try:
            then = words.index("then")
        except ValueError as exc:
            raise ParseError(f"'if' without 'then': {s!r}") from exc
        body = self._conjunction(words[1:then], s)
        head = self._conjunction(words[then + 1:], s)
        if len(head) != 1:
            raise ParseError(f"rule must conclude one thing: {s!r}")
        return Rule(head[0], tuple(body))

    def _group_rule(self, words: list[str], s: str) -> Rule:
        if words[0] == "all":
            words = words[1:]
        try:
            are = words.index("are")
        except ValueError as exc:
            raise ParseError(f"no 'are' in {s!r}") from exc
        subject = [w for w in words[:are] if w not in (",", "and")]
        if not subject or subject[-1] not in ("things", "people"):
            raise ParseError(f"expected '... things are' or '... people are': {s!r}")
        body = tuple(Atom(a, (X,)) for a in subject[:-1])
        if not body:
            raise ParseError(f"no property before 'things': {s!r}")
        head = self._predicate(["is", *words[are + 1:]], X, s)
        return Rule(head, body)

    def _plural_predicate(self, rest: list[str], s: str) -> Atom:
        negated = bool(rest) and rest[0] == "not"
        rest = rest[1:] if negated else rest
        if len(rest) != 1:
            raise ParseError(f"expected one word after 'are': {s!r}")
        word = rest[0]
        pred = singular(word) if singular(word) in self.nouns else word
        return Atom(pred, (X,), negated)

    def _conjunction(self, words: list[str], s: str) -> list[Atom]:
        parts: list[list[str]] = [[]]
        for w in words:
            if w == "and":
                parts.append([])
            elif w != ",":
                parts[-1].append(w)
        out: list[Atom] = []
        last_subject: str | None = None
        for part in parts:
            if not part:
                raise ParseError(f"empty clause in {s!r}")
            atoms = self._clause(part, last_subject, s)
            last_subject = atoms[0].args[0]
            out.extend(atoms)
        return out

    def _subject(self, words: list[str]) -> tuple[str | None, list[str]]:
        w = words[0]
        if w in _VARIABLE_WORDS:
            return X, words[1:]
        if w == "the" and len(words) > 1:
            end = 2
            while end < len(words) and words[end] not in _STOP \
                    and _verb_3sg(words[end]) not in self.verbs \
                    and (end + 1 == len(words)
                         or words[end + 1] not in ("the", *_VARIABLE_WORDS)):
                end += 1
            name = " ".join(words[1:end])
            self.definite.add(name)
            return name, words[end:]
        if w in ("is", "are", "not", "does", "do") or (len(words) == 1):
            return None, words
        return w, words[1:]

    def _clause(self, words: list[str], inherited: str | None, s: str) -> list[Atom]:
        subject, rest = self._subject(words)
        if subject is None:
            if inherited is None:
                raise ParseError(f"clause without a subject: {' '.join(words)!r} in {s!r}")
            subject = inherited
            if rest and rest[0] not in ("is", "are", "does", "do", "not") and len(rest) == 1:
                rest = ["is", *rest]
            elif rest and rest[0] == "not" and len(rest) == 2:
                rest = ["is", *rest]
        return [self._predicate(rest, subject, s)]

    def _predicate(self, rest: list[str], subject: str, s: str) -> Atom:
        if not rest:
            raise ParseError(f"nothing said about {subject} in {s!r}")
        head, tail = rest[0], rest[1:]
        if head in ("is", "are"):
            negated = bool(tail) and tail[0] == "not"
            tail = tail[1:] if negated else tail
            if tail and tail[0] in ("a", "an"):
                tail = tail[1:]
            if len(tail) != 1:
                raise ParseError(f"expected one word after '{head}': {' '.join(rest)!r} in {s!r}")
            return Atom(tail[0], (subject,), negated)
        negated = False
        if head in ("does", "do"):
            if not tail or tail[0] != "not":
                raise ParseError(f"expected 'not' after '{head}' in {s!r}")
            negated = True
            head, tail = tail[1], tail[2:] if len(tail) > 1 else []
            if not head:
                raise ParseError(f"no verb in {s!r}")
        if len(tail) > 1 and tail[0] in _PARTICLES:
            head, tail = f"{head} {tail[0]}", tail[1:]
        verb = _verb_3sg(head)
        obj, after = self._subject(tail) if tail else (None, [])
        if obj is None or after:
            raise ParseError(f"expected '{head} the <thing>': {' '.join(rest)!r} in {s!r}")
        return Atom(verb, (subject, obj), negated)


# -- ProofWriter's own structured representation ----------------------------------

_TRIPLE = re.compile(r'\("([^"]+)" "([^"]+)" "([^"]+)" "([+~-])"\)')


def _pw_atom(subject: str, verb: str, obj: str, sign: str) -> Atom:
    subj = X if subject.lower() in _VARIABLE_WORDS else subject.lower()
    negated = sign in "-~"  # "~" marks negation as failure in the closed-world files
    if verb == "is":
        return Atom(obj.lower(), (subj,), negated)
    target = X if obj.lower() in _VARIABLE_WORDS else obj.lower()
    return Atom(_verb_3sg(verb.lower()), (subj, target), negated)


def from_representation(rep: str) -> Atom | Rule:
    """ProofWriter's gold logical form for one sentence, in tahi's terms."""
    if "->" in rep:
        left, right = rep.split("->")
        body = tuple(_pw_atom(*m) for m in _TRIPLE.findall(left))
        head = [_pw_atom(*m) for m in _TRIPLE.findall(right)]
        if len(head) != 1 or not body:
            raise ParseError(f"unexpected rule representation {rep!r}")
        return Rule(head[0], body)
    found = _TRIPLE.findall(rep)
    if len(found) != 1:
        raise ParseError(f"unexpected fact representation {rep!r}")
    return _pw_atom(*found[0])


def same(a: Atom | Rule, b: Atom | Rule) -> bool:
    """Equal as logic: rule names and body order do not matter."""
    if isinstance(a, Rule) and isinstance(b, Rule):
        return a.head == b.head and sorted(a.body) == sorted(b.body)
    return a == b


def canonical(item: Atom | Rule) -> Atom | Rule:
    """Rename a rule's variables in order of first use (?v0, ?v1, ...) and sort its
    body, so two rules that differ only in variable names compare equal."""
    if isinstance(item, Atom):
        return item
    names: dict[str, str] = {}

    def term(t: str) -> str:
        if t.startswith("?"):
            names.setdefault(t, f"?v{len(names)}")
            return names[t]
        return t

    def atom(a: Atom) -> Atom:
        return Atom(a.pred, tuple(term(t) for t in a.args), a.negated)

    # Name variables from the head first: its variables all occur in the body, and the
    # head does not depend on body order.
    head = atom(item.head)
    body = sorted(atom(a) for a in sorted(item.body, key=lambda a: (a.pred, a.negated)))
    return Rule(head, tuple(body))


def translation_match(written: Iterable[Atom | Rule], gold: Iterable[Atom | Rule]) -> dict:
    """Compare the statements a model wrote with the gold logic, exactly.

    The verifier checks a proof against the theory it is given, so it cannot tell a
    wrong translation from a right one. This score can. Matching is strict: after
    variable renaming and body sorting, a written statement counts only if it equals a
    gold one, predicate and constant spelling included. It therefore undercounts
    translations that are right under another name."""
    w = {canonical(x) for x in written}
    g = {canonical(x) for x in gold}
    hit = len(w & g)
    return {"gold": len(g), "written": len(w), "matched": hit,
            "recall": hit / len(g) if g else None,
            "precision": hit / len(w) if w else None,
            "exact": bool(g) and w == g}


# -- tahi's own syntax, for a language model to write (arm 4b) ---------------------

_FORMAL_ATOM = re.compile(r"^(not\s+)?([a-z][\w ]*?)\(([^()]*)\)$")

FORMAL_SYNTAX = """One statement per line, nothing else.
A fact:      red(bob)    not red(bob)    likes(bob, cat)    not likes(bob, cat)
A rule:      big(?x) and likes(?x, cat) -> red(?x)
Variables start with ?. Use the words of the text, lower case: "the bald eagle" is bald eagle,
"likes" stays likes, "Every wumpus is a tumpus" is wumpus(?x) -> tumpus(?x)."""


FORMAL_GRAMMAR = r"""root ::= statement{1,60} "QUERY: " fact
statement ::= (fact | rule) "\n"
fact ::= "not "? name "(" name (", " name)? ")"
rule ::= atom (" and " atom){0,5} " -> " atom
atom ::= "not "? name "(" term (", " term)? ")"
term ::= "?" [a-z] | name
name ::= word ([ _] word){0,4}
word ::= [a-z] [a-z0-9]{0,19}
"""
"""`FORMAL_SYNTAX` as a grammar an inference engine can enforce while the model writes
(EBNF as XGrammar reads it). It fixes the form only: whether a statement says what the
text says, and whether a rule's head variables are bound, is still up to the model."""

_LIST_MARK = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+")
_HEADING = re.compile(r"^[A-Za-z ]+:$")


def strip_layout(text: str) -> str:
    """Remove layout that carries no logic: list marks, headings such as ``Premises:``,
    code ticks and a full stop at the end of a line. Nothing else is repaired."""
    out = []
    for line in text.splitlines():
        line = _LIST_MARK.sub("", line).strip().strip("`").strip()
        if line and not _HEADING.match(line):
            out.append(line[:-1] if line.endswith(".") else line)
    return "\n".join(out)


def formal_atom(text: str) -> Atom:
    m = _FORMAL_ATOM.match(text.strip())
    if not m:
        raise ParseError(f"not an atom: {text!r}")
    args = tuple(a.strip().lower() for a in m.group(3).split(","))
    if not all(args) or len(args) > 2:
        raise ParseError(f"atoms take one or two arguments: {text!r}")
    return Atom(m.group(2).strip().lower(), args, bool(m.group(1)))


def parse_formal(text: str, world: str = "open") -> ParsedTheory:
    """Read statements written in `FORMAL_SYNTAX`. Lines that are not statements are
    reported as failures, not skipped silently."""
    facts, rules, failures, by = [], [], [], {}
    lines = [ln.strip().strip("`").strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("#")]
    for i, line in enumerate(lines):
        try:
            if "->" in line:
                left, right = line.split("->", 1)
                body = tuple(formal_atom(p) for p in re.split(r"\s+and\s+|,\s*(?![^()]*\))", left)
                             if p.strip())
                item = Rule(formal_atom(right), body, name=f"l{i + 1}")
                rules.append(item)
            else:
                item = formal_atom(line)
                if not item.ground:
                    raise ParseError(f"a fact cannot contain a variable: {line!r}")
                facts.append(item)
            by[line] = item
        except (ParseError, ValueError) as exc:
            failures.append((line, str(exc)))
    if world == "closed":
        negated = [f for f in facts if f.negated]
        facts = [f for f in facts if not f.negated]
        failures += [(str(f), "closed world: negative facts are implied, not stated")
                     for f in negated]
    try:
        theory = Theory.of(facts, rules, world=world)
    except ValueError as exc:
        failures.append(("<theory>", str(exc)))
        theory = Theory.of(facts, [r for r in rules if not r.head.negated], world=world)
    return ParsedTheory(theory, lines, failures, by)
