import json

import pytest

from self_talk_coach.practice import coach


class Chat:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def complete(self, model, messages, timeout):
        self.calls.append((model, messages, timeout))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


CHANGE = {'you_said': 'birds eats', 'better': 'birds eat', 'why': 'plural'}
TOPIC = dict(title='Seeds', body='Sunflower harvest', language='en', models=['one', 'two'])
ENTRIES = [
    {'role': 'partner', 'text': 'Which birds?'},
    {'role': 'notice', 'text': 'internal'},
    {'role': 'learner', 'text': 'Birds eats seeds.'},
    {'role': 'learner', 'text': 'Today.'},
]


def test_improvement_retries_invalid_data_and_filters_unverified_quotes():
    good = json.dumps({'improved': 'Birds eat seeds.', 'changes': [CHANGE, dict(CHANGE, you_said='bird')]})
    chat = Chat('{}', f'```json\n{good}\n```')
    result = coach.improve_answer(chat, models=['first', 'second'], question='Food?',
                                  answer='Birds eats seeds.', language='en')
    assert result.model == 'second' and 'first' in result.notice
    assert result.dropped == 1 and [c.better for c in result.changes] == ['birds eat']
    assert chat.calls[0][2] == 60


def test_unavailable_does_not_leak_exception_details():
    with pytest.raises(coach.CoachUnavailable) as exc:
        coach.discussion_opening(Chat(TimeoutError('private'), OSError('hidden')), **TOPIC)
    assert 'TimeoutError' in str(exc.value) and 'OSError' in str(exc.value)
    assert 'private' not in str(exc.value) and 'hidden' not in str(exc.value)


def test_empty_partner_reply_names_the_cause_in_the_fallback_notice():
    reply = coach.discussion_opening(Chat('  \n', 'Explain seeds?'), **TOPIC)
    assert reply.notice == 'one failed (EmptyReply); using two'


@pytest.mark.parametrize(('language', 'requirement'), [
    ('en', 'name the topic explicitly'), ('de', 'nenne das thema ausdrücklich'),
])
def test_opening_requires_a_named_topic_in_both_languages(language, requirement):
    chat = Chat('Explain seeds?')
    coach.discussion_opening(chat, **dict(TOPIC, language=language))
    system, data = chat.calls[0][1]
    assert requirement in system['content'].lower()
    payload = data['content'].partition('Data (JSON):\n')[2]
    assert json.loads(payload)['topic'] == 'Seeds'


def test_instruction_is_repeated_at_top_of_user_message_for_gateway_ignoring_system():
    chat = Chat('What should I explain about Seeds?')
    coach.discussion_opening(chat, **TOPIC)
    system, user = chat.calls[0][1]
    assert user['content'].startswith(f"Task: {system['content']}\n\nData (JSON):\n")
    assert user['content'].endswith(json.dumps({'topic': 'Seeds', 'reference': 'Sunflower harvest', 'turns': []}))


@pytest.mark.parametrize('bad', [
    '请说明任务?', 'どの種?', '씨앗?',
    '#Reference notes?', 'Summary?\n-Point', '*Item?', 'Summary?\n1.Point',
    'Why **these** seeds?', 'A' * 300 + '?',
])
def test_partner_opening_and_reply_reject_unusable_shapes(bad):
    for call in (coach.discussion_opening, coach.discussion_reply):
        kwargs = dict(TOPIC, entries=ENTRIES) if call is coach.discussion_reply else TOPIC
        result = call(Chat(bad, 'Why seeds?'), **kwargs)
        assert result.model == 'two' and result.text == 'Why seeds?'
        assert result.notice == 'one failed (InvalidReply); using two'


@pytest.mark.parametrize('text', ['Hallo', 'Explain your day.', 'Erklär mir bitte RAG.', 'Describe seeds.'])
def test_only_follow_ups_need_a_question_mark(text):
    opened = coach.discussion_opening(Chat(text), **TOPIC)
    assert opened.text == text and opened.notice is None
    reply = coach.discussion_reply(Chat(text, 'What else?'), **TOPIC, entries=ENTRIES)
    assert reply.text == 'What else?' and 'InvalidReply' in reply.notice


def test_german_partner_and_report_prompts_use_du_and_keep_roles_clear():
    opening = Chat(
        'Erklär mir bitte den Alltag?', 'Erzähl mehr?',
        '{"improved":"Ich gehe.","changes":[]}',
        '{"covered":[],"missed":[],"errors":[],"phrasing":[]}',
    )
    coach.discussion_opening(opening, models=['one'], title='Alltag', body='notes', language='de')
    coach.discussion_reply(opening, models=['one'], title='Alltag', body='notes', language='de', entries=ENTRIES)
    coach.improve_answer(opening, models=['one'], question='Was?', answer='Ich gehe.', language='de')
    coach.discussion_notes(opening, models=['one'], title='Alltag', body='notes', language='de', entries=ENTRIES)
    for messages in (call[1] for call in opening.calls):
        assert any(word in messages[0]['content'].lower() for word in ('du', 'dich'))
    for call in opening.calls[:2]:
        for message in call[1]:
            content = message['content'].lower()
            assert 'partner' in content or 'gesprächspartner' in content
            assert 'learner' in content or 'lerner' in content


@pytest.mark.parametrize('language', ['en', 'de'])
def test_partner_role_rule_in_both_languages(language):
    chat = Chat('Explain?', 'Why?')
    coach.discussion_opening(chat, models=['one'], title='Topic', body='notes', language=language)
    coach.discussion_reply(chat, models=['one'], title='Topic', body='notes', language=language, entries=ENTRIES)
    for call in chat.calls:
        for message in call[1]:
            assert 'partner' in message['content'].lower() or 'gesprächspartner' in message['content'].lower()
            assert 'learner' in message['content'].lower() or 'lerner' in message['content'].lower()


def test_translation_is_not_filtered_as_partner_speech():
    result = coach.translate_question(Chat('**Blüten**'), models=['one'], question='Flowers?', language='de')
    assert result.text == '**Blüten**' and result.notice is None


@pytest.mark.parametrize('good', [
    'Can you explain when RAG vs fine-tuning should be chosen for knowledge versus behavior?',
    'Können Sie mir bitte den Alltag in Deutschland erklären?',
    'A' * 299 + '?',
])
def test_partner_question_guard_accepts_real_question_shapes(good):
    result = coach.discussion_opening(Chat(good), **TOPIC)
    assert result.text == good
    assert coach.discussion_reply(Chat(good), **TOPIC, entries=ENTRIES).text == good


@pytest.mark.parametrize('raw', ['{"covered":[', '{"covered":"private"}'])
def test_invalid_json_or_schema_names_the_cause_without_quoting_model_output(raw):
    with pytest.raises(coach.CoachUnavailable) as caught:
        coach.discussion_notes(Chat(raw, ' '), **TOPIC, entries=ENTRIES)
    assert str(caught.value) == 'one failed (InvalidReply); two failed (EmptyReply)'


def test_reply_includes_reference_and_learner_but_no_notices():
    chat = Chat(TimeoutError('private'), 'What about finches?')
    reply = coach.discussion_reply(chat, **TOPIC, entries=ENTRIES)
    assert 'one' in reply.notice and 'TimeoutError' in reply.notice and 'private' not in reply.notice
    messages = str(chat.calls[-1][1])
    assert 'internal' not in messages and 'Birds eats' in messages and TOPIC['body'] in messages


def test_notes_reject_partner_and_cross_turn_quotes():
    chat = Chat(json.dumps({'covered': ['seeds'], 'missed': ['sunflowers'],
                            'errors': [CHANGE, dict(CHANGE, you_said='Which birds?')],
                            'phrasing': [{'you_said': 'seeds Today', 'better': 'bad'}]}))
    notes = coach.discussion_notes(chat, **dict(TOPIC, language='de'), entries=ENTRIES)
    assert notes.dropped == 2 and 'Which birds' not in notes.markdown and 'bad' not in notes.markdown
    assert '## Besser formulieren' in notes.markdown and 'birds eat' in notes.markdown
    assert chat.calls[0][2] == 120


def test_daily_translation_uses_only_question():
    chat = Chat('Was fressen Vögel?')
    result = coach.translate_question(chat, models=['one'], question='What do birds eat?', language='de')
    assert result.text == 'Was fressen Vögel?' and 'German' in chat.calls[0][1][0]['content']
