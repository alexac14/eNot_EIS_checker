from types import SimpleNamespace
import pytest
from enot_app import driver as module
from enot_app.driver import WindowsDriver
from enot_app.engine import StopToken,AutomationError,StopRequested


class Clock:
    def __init__(self): self.now=0
    def monotonic(self): return self.now
    def wait(self,seconds): self.now+=seconds


def ready_driver(monkeypatch,ready_after,timeout=45):
    clock=Clock()
    monkeypatch.setattr(module.time,'monotonic',clock.monotonic)
    driver=WindowsDriver({'timeout':timeout},StopToken())
    driver.stop.event=SimpleNamespace(wait=clock.wait,is_set=lambda:False)
    driver.guard=lambda:driver.stop.check()
    driver._surface_ready=lambda p:clock.now>=ready_after
    return driver,clock


@pytest.mark.parametrize('loaded_at',[0,2,8,17,35])
def test_continue_immediately_when_page_ready(monkeypatch,loaded_at):
    driver,clock=ready_driver(monkeypatch,loaded_at)
    driver.wait_ready('zags')
    assert loaded_at <= clock.now < loaded_at+.21


def test_25_second_load_is_awaited(monkeypatch):
    driver,clock=ready_driver(monkeypatch,25)
    driver.wait_ready('contracts')
    assert 25<=clock.now<25.21


def test_timeout_and_stop(monkeypatch):
    driver,clock=ready_driver(monkeypatch,100)
    with pytest.raises(AutomationError):driver.wait_ready('registry')
    assert 45<=clock.now<45.5
    clock.now=0
    driver.guard=lambda: (_ for _ in ()).throw(StopRequested('F8')) if clock.now>=3 else None
    with pytest.raises(StopRequested):driver.wait_ready('registry')
    assert clock.now<4


def test_specific_tab_markers_not_just_add(monkeypatch):
    driver=WindowsDriver({'ocr':False},StopToken())
    class Control:
        def __init__(self,name):self.name=name;self.enabled=True
        def window_text(self):return self.name
        def is_enabled(self):return self.enabled
        def rectangle(self):return SimpleNamespace(left=1,top=2,right=3,bottom=4)
    driver.main=SimpleNamespace(window_text=lambda:'Реестр нотариальных действий ЕИС')
    controls=[Control('Добавить'),Control('Поиск брачных договоров')]
    driver.controls=lambda:controls
    assert driver._surface_ready('registry')
    controls[1].enabled=False
    assert not driver._surface_ready('registry')
    controls[1].enabled=True
    assert not driver._surface_ready('contracts')
    controls.append(Control('ФИО стороны брачного договора'))
    assert driver._surface_ready('contracts')
    assert not driver._surface_ready('zags')


def test_final_f5_only_main_window_and_no_modal(monkeypatch):
    import pywinauto.keyboard
    keys=[]
    monkeypatch.setattr(pywinauto.keyboard,'send_keys',lambda key,**kw:keys.append(key))
    driver=WindowsDriver({},StopToken())
    driver.main=SimpleNamespace(handle=10)
    driver.scope=driver.main
    driver._dialogs=lambda:[]
    driver.guard=lambda:None
    driver.finalize_dispatch()
    assert keys==['{F5}']
    driver.scope=SimpleNamespace(handle=11)
    with pytest.raises(AutomationError):driver.finalize_dispatch()
    driver.scope=driver.main
    driver._dialogs=lambda:[11]
    with pytest.raises(AutomationError):driver.finalize_dispatch()
    assert keys==['{F5}']


def test_stage_opening_delays(monkeypatch):
    driver=WindowsDriver({},StopToken())
    calls=[]
    driver.guard=lambda:None
    driver.click=lambda text,*args:calls.append(('click',text))
    driver.wait_ready=lambda page:calls.append(('wait',page))
    driver.open_zags()
    driver.open_contracts()
    assert calls==[('click','Запросы в ЗАГС'),('wait','zags'),
                   ('click','Реестр нотариальных действий ЕИС'),('wait','registry'),
                   ('click','Поиск брачных договоров'),('wait','contracts')]


def test_old_settings_do_not_restore_minimum_delays(tmp_path):
    import json
    from enot_app.storage import Repository
    saved=dict(notary='Тестовая Настройка',timeout=45,zags_load_min=10,registry_load_min=15,contracts_load_min=2)
    (tmp_path/'settings.json').write_text(json.dumps(saved),encoding='utf-8')
    repo=Repository(tmp_path)
    assert repo.settings['notary']=='Тестовая Настройка' and repo.settings['timeout']==45
    assert not any(k.endswith('_load_min') for k in repo.settings)
    assert not any(k.endswith('_load_min') for k in json.loads((tmp_path/'settings.json').read_text(encoding='utf-8')))
