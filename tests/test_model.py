from mappings.model import COLUMNS, ID_KEYS, UNIQUE_KEYS


def test_columns_are_unique_and_start_with_the_key():
    assert COLUMNS[0] == 'mal_id'
    assert len(set(COLUMNS)) == len(COLUMNS)


def test_unique_keys_are_known_ids():
    assert set(UNIQUE_KEYS) <= set(ID_KEYS)
