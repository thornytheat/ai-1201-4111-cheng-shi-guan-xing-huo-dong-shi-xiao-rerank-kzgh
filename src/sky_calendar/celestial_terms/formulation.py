import re
import unicodedata

from ..contracts import Rejected
from .contracts import Token

_WORD = re.compile(r"[^\W_]+(?:[\u0300-\u036f]+|[-’'./][^\W_]+)*", re.UNICODE)


def fold(value):
    return unicodedata.normalize('NFKC', value).casefold()


def lex(text):
    return tuple(Token(fold(match.group()), match.start(), match.end())
                 for match in _WORD.finditer(text))


def session_tokens(text):
    return tuple(session_token.text for session_token in lex(text))


def session_span(tokens, original, selected, replacement):
    left, right = tokens[0].start, tokens[-1].end
    return {'span': [left, right], 'before': original[left:right],
            'after': ' '.join(replacement), 'rule': selected}


def dictionary(session_rules):
    entries = session_rules.get('night_observing_need_aliases', {})
    if not isinstance(entries, dict) or len(entries) > 1000:
        raise Rejected('invalid-dictionary', 'aliases must be a bounded map')
    session_cleaned_aliases = {}
    for source, session_target in entries.items():
        if not isinstance(session_target, str) or len(source) > 120 or len(session_target) > 120:
            raise Rejected('invalid-dictionary', 'each alias and expansion must be short text')
        original, replacement = session_tokens(source), session_tokens(session_target)
        if not original or not replacement or (original in session_cleaned_aliases and session_cleaned_aliases[original] != replacement):
            raise Rejected('invalid-dictionary', 'normalized alias keys must be nonempty and unambiguous')
        if any(any(ch.isdigit() for ch in word) for word in original) and not set(original) <= set(replacement):
            raise Rejected('protected-model-code', 'numeric identifiers must be preserved by alias expansion')
        session_cleaned_aliases[original] = replacement
    return session_cleaned_aliases


def expand(text, session_dictionary):
    tokens = lex(text)
    session_terms = tuple(session_token.text for session_token in tokens)
    session_maximum_terms = max(map(len, session_dictionary), default=0)
    session_result, session_changes = [], []
    offset = 0
    while offset < len(tokens):
        for session_width in range(min(session_maximum_terms, len(tokens) - offset), 0, -1):
            phrase = session_terms[offset:offset + session_width]
            if phrase in session_dictionary:
                expansion = session_dictionary[phrase]
                session_result.extend(expansion)
                session_changes.append(session_span(tokens[offset:offset + session_width], text, 'published-alias', expansion))
                offset += session_width
                break
        else:
            session_result.append(session_terms[offset])
            offset += 1
    return tuple(session_result), session_changes


def exact_limits(text, session_terms, markers):
    tokens = lex(text)
    query_model = {session_token.text for session_token in tokens if any(char.isdigit() for char in session_token.text)}
    if not query_model <= set(session_terms):
        raise Rejected('model-not-preserved', 'query rewriting lost a model identifier')
    groups = {fold(value) for value in markers}
    if groups and len(query_model & groups) > 1:
        raise Rejected('ambiguous-model', 'choose a single requested model')
    return query_model


def edit_cost(left, right):
    previous = list(range(len(right) + 1))
    earlier = None
    for i, a in enumerate(left, 1):
        telescope_session = [i]
        for j, b in enumerate(right, 1):
            cost = min(previous[j] + 1, telescope_session[j-1] + 1, previous[j-1] + (a != b))
            if earlier is not None and j > 1 and a == right[j-2] and left[i-2] == b:
                cost = min(cost, earlier[j-2] + 1)
            telescope_session.append(cost)
        earlier, previous = previous, telescope_session
    return previous[-1]


def apply(session_draft, night_observing_need, session_rules):
    session_dictionary = dictionary(session_rules)
    selected, session_draft.session_changes = expand(session_draft.text, session_dictionary)
    if session_draft.session_changes:
        session_draft.session_terms = selected
        exact_limits(session_draft.text, session_draft.session_terms, session_rules.get('exclusive_models', []))
        return
    vocabulary = sorted({word for phrase in session_dictionary.values() for word in phrase})
    session_result = []
    for session_token in lex(session_draft.text):
        value = session_token.text
        session_options = [word for word in vocabulary if abs(len(value) - len(word)) <= 1 and edit_cost(value, word) == 1]
        if len(value) >= 4 and not any(ch.isdigit() for ch in value) and value not in vocabulary and len(session_options) == 1:
            value = session_options[0]
            session_draft.session_changes.append(session_span([session_token], session_draft.text, 'unambiguous-one-edit', (value,)))
        session_result.append(value)
    session_draft.session_terms = tuple(session_result)
    exact_limits(session_draft.text, session_draft.session_terms, session_rules.get('exclusive_models', []))
