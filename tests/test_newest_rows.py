from types import SimpleNamespace
import pytest
from enot_app.driver import WindowsDriver
from enot_app.engine import StopToken, AutomationError

PERSON = dict(fio='Примеров Алексей Игоревич', dob='01.02.1985')


def request(kind, fio=PERSON['fio'], dob=PERSON['dob'], status='не подписан', date='30.10.2026 12:00:00'):
    return f'{date} {fio} {dob} {kind} {status}'


def driver_with_rows(texts):
    driver = WindowsDriver({}, StopToken())
    driver.table_rows = lambda: [(text, object()) for text in texts]
    return driver


@pytest.mark.parametrize('reverse', [False, True])
def test_both_new_zags_rows_must_be_at_top_in_either_order(reverse):
    kinds = ('расторжение брака', 'заключение брака')
    new = [request(k) for k in kinds]
    if reverse:
        new.reverse()
    driver = driver_with_rows(new + [request(kinds[0], status='подписан', date='01.01.2020')])
    assert driver.newest_requests_ready(PERSON, kinds)


def test_old_rows_above_new_requests_are_rejected():
    kinds = ('расторжение брака', 'заключение брака')
    driver = driver_with_rows([request(kinds[0], fio='Другой Участник Сделки', status='подписан')]
                              + [request(k) for k in kinds])
    assert not driver.newest_requests_ready(PERSON, kinds)


@pytest.mark.parametrize('rows', [
    [request('брачный договор', dob='02.02.1985')],
    [request('брачный договор', fio='Другой Участник Сделки')],
    [request('брачный договор', status='подписан')],
    [],
])
def test_wrong_or_old_contract_is_not_accepted(rows):
    assert not driver_with_rows(rows).newest_requests_ready(PERSON, (None,))


def test_repeat_keeps_new_contract_first_and_old_history_below():
    newest = request('брачный договор')
    old = request('брачный договор', status='подписан', date='01.01.2020')
    driver = driver_with_rows([newest, old])
    assert driver.newest_requests_ready(PERSON, (None,))
    assert [text for text, _ in driver.records(PERSON, None)] == [newest, old]


def test_native_table_uses_row_indices_not_screen_rectangle_order():
    # После прокрутки координаты скрытых строк могут совпадать: порядок берём из таблицы.
    data = [['new', PERSON['fio']], ['old', PERSON['fio']]]
    class Cell:
        def __init__(self, i, j): self.i, self.j = i, j
        def text(self): return data[self.i][self.j]
    table = SimpleNamespace(rectangle=lambda:SimpleNamespace(left=0, top=0, right=50, bottom=50),
                            item_count=lambda:2, column_count=lambda:2, get_item=lambda i,j:Cell(i,j))
    driver = WindowsDriver({}, StopToken())
    driver.controls = lambda kinds:[table]
    assert [text for text, _ in driver.table_rows()] == ['new '+PERSON['fio'], 'old '+PERSON['fio']]


def test_duplicate_zags_kind_cannot_replace_second_kind():
    kind = 'заключение брака'
    driver = driver_with_rows([request(kind), request(kind)])
    assert not driver.newest_requests_ready(PERSON, ('расторжение брака', kind))
