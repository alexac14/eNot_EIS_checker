import copy
import datetime as dt
import json
import socket
import pytest
from enot_app.domain import validate, valid_snils, normalized, pick_certificate
from enot_app.storage import Repository, new_run
from enot_app.engine import Runner, StopToken, AutomationError
from enot_app.driver import confirmed


@pytest.fixture
def person():
    return dict(fio='Примеров Алексей Игоревич',dob='01.02.1985',passport='45 15 123456',issued='03.04.2015',snils='')


def test_validation_masks_and_strict_errors(person):
    p = dict(person,fio=' примерОВ   алексей игоревич ',dob='01021985',passport='4515123456')
    assert validate([p],'Нотариус',True,today=dt.date(2026,10,30)).errors == {}
    assert normalized(p)['fio'] == 'Примеров Алексей Игоревич'
    invalid = dict(person,fio='Примеров Aлексей Игоревич',dob='31021985',issued='01.01.1990',snils='11223344596')
    errors = validate([invalid],'Нотариус',True).errors
    assert all((0,k) in errors for k in ('fio','dob','snils'))
    assert validate([person],None,False).errors.keys() == {(-1,'signer'),(-1,'key')}


def test_age_and_duplicates(person):
    assert (0,'issued') in validate([dict(person,issued='01.01.1990')],'ВРИО',True).errors
    assert (1,'fio') in validate([person,person],'Нотариус',True).errors
    assert validate([person],'ВРИО',True,seen={((person['fio'].casefold(),person['dob']),dt.date.today().isoformat())}).warnings


def test_snils():
    assert valid_snils('112-233-445 95')
    assert not valid_snils('112-233-445 96')
    assert not valid_snils('112233445')


def test_certificates():
    owner='Примерова Анна Сергеевна'
    items = ['квалифицированные сертификаты',
             'нотариус '+owner+' действует до 01.11.2026 15:31:06',
             'нотариус '+owner+' действует до 27.06.2028 15:58:02',
             'врио '+owner+' действует до 27.06.2030']
    assert pick_certificate(items,'Нотариус',owner,dt.datetime(2026,10,30)) == 2
    assert pick_certificate(items,'ВРИО',owner,dt.datetime(2026,10,30)) == 3
    with pytest.raises(ValueError):
        pick_certificate(items,'Нотариус',owner,dt.datetime(2040,1,1))


def test_status_negation():
    for value in ('подписан','подписано','отправлен','выполнен'):
        assert confirmed(value)
    assert not confirmed('не подписан')
    assert not confirmed('не подписано')


@pytest.mark.parametrize('encrypt',[False,True])
def test_persistent_deals_and_interruption(tmp_path,person,encrypt):
    repo=Repository(tmp_path)
    repo.settings['encrypt']=encrypt
    a=repo.create('Звенигородская: 25 / ООО?',people=[person])
    b=repo.create('Звенигородская: 25 / ООО?',people=[person])
    assert a['folder'] != b['folder']
    run=new_run([person],'Нотариус')
    repo.save_run(a,run)
    read=repo.list()
    assert len(read)==2 and read[0]['people']==[person]
    assert read[0]['runs'][0]['status']=='interrupted'
    if encrypt:
        assert 'Примеров' not in (repo.folder(a)/'participants.json').read_text(encoding='utf-8')
    with pytest.raises(ValueError):
        repo.folder(dict(folder='../out'))
    repo.delete(a)
    assert len(repo.list())==1


class SimulatedDriver:
    def __init__(self,fail=None):
        self.actions=[]
        self.fail=fail
    def prepare(self): pass
    def open_zags(self): pass
    def create_zags(self,p): self.actions.append('zags')
    def sign_record(self,p,kind,signer):
        if kind==self.fail:
            raise AutomationError('Подписание не подтверждено.')
        self.actions.append('sign')
    def open_contracts(self): pass
    def create_contract(self,p): self.actions.append('contract')
    def finalize_dispatch(self): self.actions.append('F5')


def test_execution_all_people_and_partial_failure(person):
    saved=[]
    run=new_run([person]*4,'ВРИО')
    Runner(SimulatedDriver('never'),lambda r:saved.append(copy.deepcopy(r))).execute(run,StopToken())
    assert run['status']=='completed' and len(run['steps'])==23 and run['f5_sent']
    assert run['schema']==2
    failing=new_run([person],'Нотариус')
    driver=SimulatedDriver('расторжение брака')
    Runner(driver,lambda r:None).execute(failing,StopToken())
    assert failing['status']=='failed' and failing['steps'][-1]['status']=='uncertain'
    assert driver.actions==['zags']


def test_emergency_stop_before_mutation(person):
    token=StopToken()
    token.stop()
    driver=SimulatedDriver()
    run=new_run([person],'ВРИО')
    Runner(driver,lambda r:None).execute(run,token)
    assert run['status']=='stopped' and not driver.actions


def test_network_guard():
    # Отдельный процесс: audit hook нельзя снять в рамках pytest.
    import subprocess, sys
    command='from enot_app.privacy import install; install(); import socket; socket.getaddrinfo("example.com",443)'
    p=subprocess.run([sys.executable,'-c',command],capture_output=True,text=True,encoding='utf-8',errors='replace')
    assert p.returncode != 0 and 'PermissionError' in p.stderr


def test_batch_order_and_single_final_f5(person):
    class Ordered(SimulatedDriver):
        def open_zags(self): self.actions.append(('open','zags'))
        def open_contracts(self): self.actions.append(('open','contracts'))
        def create_zags(self,p): self.actions.append(('zags',p['fio']))
        def create_contract(self,p): self.actions.append(('contract',p['fio']))
        def sign_record(self,p,kind,signer): self.actions.append(('sign',p['fio'],kind))
    names=['Первый','Второй','Третий']
    driver=Ordered()
    run=new_run([dict(person,fio=n) for n in names],'ВРИО')
    Runner(driver,lambda r:None).execute(run,StopToken())
    expected=[('open','zags')]
    for n in names:
        expected += [('zags',n),('sign',n,'расторжение брака'),('sign',n,'заключение брака')]
    expected += [('open','contracts')]
    for n in names:
        expected += [('contract',n),('sign',n,None)]
    expected += ['F5']
    assert driver.actions==expected
    assert run['status']=='completed' and run['steps'][-1]['person'] is None


def test_failure_in_contracts_does_not_press_f5(person):
    driver=SimulatedDriver(None)
    run=new_run([person]*2,'Нотариус')
    Runner(driver,lambda r:None).execute(run,StopToken())
    assert driver.actions[:6]==['zags','sign','sign']*2
    assert 'F5' not in driver.actions and not run['f5_sent']
    assert run['status']=='failed'


def test_f5_failure_is_not_completed(person):
    class FailF5(SimulatedDriver):
        def finalize_dispatch(self): raise AutomationError('Окно потеряло фокус.')
    run=new_run([person],'ВРИО')
    Runner(FailF5('never'),lambda r:None).execute(run,StopToken())
    assert run['status']=='failed' and run['steps'][-1]['status']=='uncertain'
    assert not run['f5_sent']
