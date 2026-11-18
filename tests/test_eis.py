"""Порядок всех этапов, неполный результат и защита отправки ЕИС."""
import copy
from types import SimpleNamespace
import pytest
from enot_app.eis_driver import EISDriver, JournalRecord, label_name
from enot_app.engine import Runner, StopToken, AutomationError
from enot_app.storage import new_run


@pytest.fixture
def people():
    return [dict(fio=name,dob='01.02.1985',passport='45 15 123456',issued='03.04.2015',
                 snils='112-233-445 95' if i%2==0 else '')
            for i,name in enumerate(['Примеров Алексей Игоревич','Образцова Анна Сергеевна','Тестов Павел Олегович'])]


class Enot:
    def __init__(self,actions):self.actions=actions
    def prepare(self):self.actions.append('prepare:enot')
    def guard(self):pass
    def open_zags(self):self.actions.append('open:zags')
    def create_zags(self,p):self.actions.append(('zags',p['fio']))
    def sign_record(self,p,k,s):self.actions.append(('sign',p['fio'],k))
    def open_contracts(self):self.actions.append('open:contracts')
    def create_contract(self,p):self.actions.append(('contract',p['fio']))
    def finalize_dispatch(self):self.actions.append('F5')


class Eis:
    def __init__(self,actions,fail=None):self.actions,self.fail=actions,fail
    def prepare(self):
        if self.fail=='prepare':raise AutomationError('ЕИС не запущен.')
        self.actions.append('prepare:eis')
    def activate(self):self.actions.append('activate:eis')
    def open_population(self):self.actions.append('open:population')
    def open_capacity(self):self.actions.append('open:capacity')
    def create_population(self,p):
        if self.fail=='population':raise AutomationError('Новая запись не подтверждена.')
        self.actions.append(('population',p['fio']))
    def create_capacity(self,p):self.actions.append(('capacity',p['fio']))


@pytest.mark.parametrize('count',[1,3])
@pytest.mark.parametrize('has_snils',[False,True])
@pytest.mark.parametrize('with_enot',[False,True])
def test_all_people_per_stage(people,count,has_snils,with_enot):
    people=[dict(p,snils='112-233-445 95' if has_snils else '') for p in people[:count]]
    actions=[]
    run=new_run(people,'Нотариус')
    Runner(Enot(actions) if with_enot else None,lambda r:None,eis_driver=Eis(actions)).execute(run,StopToken())
    assert run['status']=='completed'
    population=[('population',p['fio']) for p in people]
    start=actions.index('open:population')
    assert actions[start+1:start+1+count]==population
    if has_snils:
        assert actions[start+1+count]=='open:capacity'
        assert actions[-count:]==[('capacity',p['fio']) for p in people]
    else:assert 'open:capacity' not in actions and run['capacity_skipped']==list(range(1,count+1))
    if with_enot:assert actions.index('F5') < actions.index('activate:eis') and actions.count('F5')==1
    assert 'Участник' not in run['note'] and '\n' not in run['note']


def test_missing_eis_does_not_start_enot(people):
    actions=[]
    run=new_run(people,'ВРИО')
    Runner(Enot(actions),lambda r:None,eis_driver=Eis(actions,'prepare')).execute(run,StopToken())
    assert not actions and run['status']=='failed' and not run['steps']


def test_eis_failure_keeps_enot_success_and_stops_without_retry(people):
    actions=[]; saved=[]
    run=new_run(people,'ВРИО')
    Runner(Enot(actions),lambda r:saved.append(copy.deepcopy(r)),eis_driver=Eis(actions,'population')).execute(run,StopToken())
    assert run['status']=='failed' and run['f5_sent']
    assert run['steps'][-1]['status']=='uncertain' and run['steps'][-1]['person']==1
    assert 'Участник 1' in run['note'] and 'регистр населения' in run['note']
    assert 'open:capacity' not in actions
    assert len([s for s in run['steps'] if s['code']=='ЕИС: отправить запрос в регистр населения'])==1


def test_mixed_snils_only_selected_people(people):
    actions=[];run=new_run(people,'Нотариус')
    Runner(None,lambda r:None,eis_driver=Eis(actions)).execute(run,StopToken())
    assert run['capacity_skipped']==[2]
    assert [a for a in actions if isinstance(a,tuple) and a[0]=='capacity']==[('capacity',people[i]['fio']) for i in (0,2)]


def test_journal_requires_structured_numbered_columns():
    headers=['Дата запроса','Номер','ФИО','Дата рождения','Статус запроса']
    rows=[['02.11.2026','26-1','Примеров Алексей Игоревич','01.02.1985','отправлен']]
    assert EISDriver.parse_journal(headers,rows)[0].number=='26-1'
    for bad_headers,bad_rows in [(headers,rows*2),(headers,[rows[0][:-1]]),(headers[:-1],[]),(['ФИО'],[])]:
        with pytest.raises(AutomationError):EISDriver.parse_journal(bad_headers,bad_rows)


@pytest.mark.parametrize('case',['ok','missing','other_person','duplicate','rejected','draft','wrong_type','wrong_snils'])
def test_confirmation_does_not_accept_wrong_or_old_record(people,case):
    person=people[0];driver=EISDriver({},StopToken());driver.page='capacity';driver.guard=lambda:None;driver._ready=lambda page:True
    record=JournalRecord('26-2',person['fio'],person['dob'],'отправлен','О дееспособности',person['snils'])
    rows=[record]
    if case=='missing':rows=[]
    elif case=='other_person':rows=[JournalRecord('26-2','Другой Участник Тестовый',person['dob'],'отправлен')]
    elif case=='duplicate':rows=[record,JournalRecord('26-3',person['fio'],person['dob'],'отправлен')]
    elif case=='rejected':rows=[JournalRecord('26-2',person['fio'],person['dob'],'ошибка отправки','О дееспособности',person['snils'])]
    elif case=='draft':rows=[JournalRecord('26-2',person['fio'],person['dob'],'черновик','О дееспособности',person['snils'])]
    elif case=='wrong_type':rows=[JournalRecord('26-2',person['fio'],person['dob'],'отправлен','О родительских правах',person['snils'])]
    elif case=='wrong_snils':rows=[JournalRecord('26-2',person['fio'],person['dob'],'отправлен','О дееспособности','000-000-000 00')]
    driver.journal_records=lambda:rows
    if case in ('ok','missing','draft'):assert driver._confirm_sent(person,{'26-1'}) == (case=='ok')
    else:
        with pytest.raises(AutomationError):driver._confirm_sent(person,{'26-1'})


def test_identification_ignores_display_case_but_not_other_person(people):
    p=people[0]
    assert JournalRecord('1',p['fio'].upper(),p['dob'],'отправлен').matches(p,'population')
    assert not JournalRecord('1','Дополнительное '+p['fio'],p['dob'],'отправлен').matches(p,'population')
    assert label_name('Фамилия: *')=='фамилия'


def test_unavailable_navigation_stops_without_ocr_clicks():
    driver=EISDriver({},StopToken());driver.scope=object();driver.guard=lambda:None
    driver.controls=lambda *a:[]
    driver.ocr=SimpleNamespace(lines=lambda *a: (_ for _ in ()).throw(AssertionError('EIS OCR must not be used')))
    assert not driver.navigation_present('Запросы в регистр населения')
    with pytest.raises(AutomationError):driver.navigate('Запросы в регистр населения')
