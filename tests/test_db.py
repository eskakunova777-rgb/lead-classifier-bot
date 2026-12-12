import csv
import io

import pytest

from db import Repository


@pytest.fixture
def repo(tmp_path):
    return Repository(tmp_path / "test.db")


def add(repo, chat_id=1, category="service_request", urgency="medium", text="текст"):
    return repo.add(chat_id, text, category, urgency, "выжимка", "шаг", "тест")


def test_add_returns_growing_ids(repo):
    assert add(repo) == 1
    assert add(repo) == 2


def test_last_newest_first_and_limit(repo):
    for i in range(7):
        add(repo, text=f"сообщение {i}")
    last = repo.last(1, limit=3)
    assert [r.text for r in last] == ["сообщение 6", "сообщение 5", "сообщение 4"]


def test_chats_are_isolated(repo):
    add(repo, chat_id=1)
    add(repo, chat_id=2, category="spam")
    assert repo.stats(1) == {"service_request": 1}
    assert repo.stats(2) == {"spam": 1}
    assert len(repo.last(3)) == 0


def test_stats_sorted_by_count(repo):
    add(repo, category="spam")
    add(repo, category="price_question")
    add(repo, category="price_question")
    assert list(repo.stats(1).items()) == [("price_question", 2), ("spam", 1)]


def test_urgent_count(repo):
    add(repo, urgency="high")
    add(repo, urgency="low")
    add(repo, urgency="high")
    assert repo.urgent_count(1) == 2


def test_export_csv_has_bom_header_and_rows(repo):
    add(repo, text="Нужен бот; срочно")
    data = repo.export_csv(1)
    assert data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
    assert rows[0][:3] == ["id", "created_at", "category"]
    assert rows[1][6] == "Нужен бот; срочно"


def test_data_survives_reopen(tmp_path):
    path = tmp_path / "keep.db"
    add(Repository(path))
    assert Repository(path).stats(1) == {"service_request": 1}
