from kvr_rapid_fire.broker_archive import (
    BrokerDealArchive,
    account_scoped_archive_path,
)


def broker_deal(ticket, *, magic=26112901, profit=0.0):
    return {
        "ticket": ticket,
        "position_id": 7000 + ticket,
        "magic": magic,
        "symbol": "XAUUSD",
        "entry_name": "IN",
        "profit": profit,
    }


def test_archive_persists_only_new_kvr_deal_tickets_and_survives_reload(tmp_path):
    path = tmp_path / "broker_deals.jsonl"
    archive = BrokerDealArchive(path, magic=26112901)

    assert archive.append([
        broker_deal(1),
        broker_deal(2, profit=4.5),
        broker_deal(3, magic=999),
        broker_deal(0),
    ]) == 2
    assert archive.append([broker_deal(1), broker_deal(2), broker_deal(4)]) == 1

    reloaded = BrokerDealArchive(path, magic=26112901)
    assert reloaded.archived_ticket_count == 3
    assert [deal["ticket"] for deal in reloaded.read_deals()] == [1, 2, 4]


def test_archive_ignores_malformed_lines_and_non_kvr_records(tmp_path):
    path = tmp_path / "broker_deals.jsonl"
    record = '{"event":"BROKER_DEAL_CAPTURED","deal":{"ticket":9,"magic":26112901}}'
    path.write_text(
        record + "\n" + record + "\n" + "not-json\n" + "[]\n",
        encoding="utf-8",
    )

    reloaded = BrokerDealArchive(path, magic=26112901)
    assert reloaded.archived_ticket_count == 1
    assert [deal["ticket"] for deal in reloaded.read_deals()] == [9]
    assert reloaded.append([broker_deal(9), broker_deal(10, magic=123)]) == 0


def test_archive_path_is_stable_and_isolated_per_broker_account(tmp_path):
    journal = tmp_path / "execution_journal.jsonl"
    account_a = {"login": 12345, "server": "Deriv-Demo"}
    account_b = {"login": 67890, "server": "Deriv-Demo"}

    path_a = account_scoped_archive_path(journal, account_a)
    assert path_a == account_scoped_archive_path(journal, account_a)
    assert path_a != account_scoped_archive_path(journal, account_b)
    assert path_a.parent == journal.parent
    assert "12345" not in path_a.name
    assert "Deriv" not in path_a.name


def test_archives_are_isolated_by_version_magic_and_start_at_zero(tmp_path):
    old_version = BrokerDealArchive(
        tmp_path / "V1" / "broker_deals.jsonl", magic=26112901,
    )
    new_version = BrokerDealArchive(
        tmp_path / "M5M15_V1" / "broker_deals.jsonl", magic=26120505,
    )
    deals = [broker_deal(101, magic=26112901), broker_deal(202, magic=26120505)]

    assert old_version.archived_ticket_count == 0
    assert new_version.archived_ticket_count == 0
    assert old_version.append(deals) == 1
    assert new_version.append(deals) == 1
    assert [deal["ticket"] for deal in old_version.read_deals()] == [101]
    assert [deal["ticket"] for deal in new_version.read_deals()] == [202]
    assert old_version.archived_ticket_count == new_version.archived_ticket_count == 1
