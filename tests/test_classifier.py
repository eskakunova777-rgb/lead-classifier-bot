import pytest

from classifier import Classification, ParseError, classify, format_result, parse_response

GOOD = '{"category": "service_request", "urgency": "high", "summary": "Нужен бот записи", "next_step": "Созвониться"}'


def test_parse_clean_json():
    c = parse_response(GOOD)
    assert c == Classification("service_request", "high", "Нужен бот записи", "Созвониться")
    assert c.category_label == "Заявка на услугу"


def test_parse_markdown_fence():
    assert parse_response(f"```json\n{GOOD}\n```").category == "service_request"


def test_parse_json_inside_text():
    assert parse_response(f"Вот результат: {GOOD} Надеюсь, помог.").urgency == "high"


def test_parse_russian_labels_and_case():
    text = '{"category": "Спам", "urgency": "НИЗКАЯ", "summary": "реклама", "next_step": "удалить"}'
    c = parse_response(text)
    assert (c.category, c.urgency) == ("spam", "low")


def test_parse_collapses_whitespace_and_truncates():
    long = "слово " * 200
    c = parse_response(
        '{"category": "other", "urgency": "low", "summary": "  много\\n  пробелов ", "next_step": "%s"}' % long)
    assert c.summary == "много пробелов"
    assert len(c.next_step) <= 300 and c.next_step.endswith("…")


@pytest.mark.parametrize("bad, reason", [
    ("", "пустой"),
    ("Не могу ответить", "нет JSON"),
    ('{"category": "spam", "urgency": "low", "summary": "x",}', "битый JSON"),
    ('["spam"]', "JSON-объект"),
    ('{"category": "spam", "urgency": "low"}', "нет полей"),
    ('{"category": "vip", "urgency": "low", "summary": "x", "next_step": "y"}', "category"),
    ('{"category": "spam", "urgency": "asap", "summary": "x", "next_step": "y"}', "urgency"),
    ('{"category": "spam", "urgency": "low", "summary": "  ", "next_step": "y"}', "summary"),
], ids=["empty", "no_json", "broken_json", "not_object", "missing_fields",
        "bad_category", "bad_urgency", "empty_summary"])
def test_parse_rejects_bad_answers(bad, reason):
    with pytest.raises(ParseError, match=reason):
        parse_response(bad)


class FakeClient:
    """Отдаёт заранее заданные ответы и запоминает, что у него спросили."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete(self, system, user):
        self.prompts.append(user)
        return self.answers.pop(0)


def test_classify_first_try():
    client = FakeClient(GOOD)
    assert classify(client, "Нужен бот").category == "service_request"
    assert len(client.prompts) == 1


def test_classify_retries_after_broken_json():
    client = FakeClient("{сломано", GOOD)
    assert classify(client, "Нужен бот", retries=2).urgency == "high"
    assert len(client.prompts) == 2
    assert "не прошёл проверку" in client.prompts[1]


def test_classify_gives_up_after_retries():
    client = FakeClient("нет", "нет", "нет")
    with pytest.raises(ParseError, match="3 раза"):
        classify(client, "текст", retries=2)


def test_classify_rejects_empty_message():
    with pytest.raises(ParseError):
        classify(FakeClient(GOOD), "   ")


def test_format_result_escapes_html():
    c = Classification("spam", "low", "<script>", "удалить & забыть")
    out = format_result(c)
    assert "&lt;script&gt;" in out and "&amp;" in out and "Спам" in out
