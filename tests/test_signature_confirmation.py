from types import SimpleNamespace
import pytest
import win32gui
import pywinauto.keyboard
from enot_app.driver import WindowsDriver
from enot_app.engine import StopToken,AutomationError,StopRequested
from enot_app import driver as module


class Control:
    def __init__(self,handle,text,kind='Button',enabled=True):
        self.handle,self.text,self.kind,self.enabled=handle,text,kind,enabled
    def class_name(self):return self.kind
    def window_text(self):return self.text
    def is_visible(self):return True
    def is_enabled(self):return self.enabled


def setup(monkeypatch,appears=.05,focus=31,controls=None,foreground=None):
    clock=SimpleNamespace(now=0,alive=True)
    monkeypatch.setattr(module.time,'monotonic',lambda:clock.now)
    stop=StopToken()
    stop.event=SimpleNamespace(wait=lambda seconds:setattr(clock,'now',clock.now+seconds),is_set=lambda:False)
    driver=WindowsDriver({'timeout':.2},stop)
    driver.main=SimpleNamespace(handle=10)
    owner={20:10,30:20,40:0}
    monkeypatch.setattr(win32gui,'GetWindow',lambda handle,kind:owner.get(handle,0))
    monkeypatch.setattr(win32gui,'GetForegroundWindow',foreground or (lambda:10 if clock.now<appears else 30))
    monkeypatch.setattr(win32gui,'IsWindow',lambda handle:handle==10 or clock.alive)
    monkeypatch.setattr(win32gui,'IsWindowVisible',lambda handle:clock.alive)
    buttons=controls if controls is not None else [Control(31,'ОК'),Control(32,'ОТМЕНА')]
    popup=SimpleNamespace(handle=30,descendants=lambda:buttons,is_enabled=lambda:True,
                          get_focus=lambda:SimpleNamespace(handle=focus))
    driver._signature_popup=lambda handle:popup
    keys=[]
    def send(key,**kwargs):
        keys.append(key)
        clock.alive=False
    monkeypatch.setattr(pywinauto.keyboard,'send_keys',send)
    return driver,clock,keys


def test_expected_focused_popup_receives_one_enter(monkeypatch):
    driver,clock,keys=setup(monkeypatch)
    driver.confirm_signature(20)
    assert keys==['{ENTER}'] and .05<=clock.now<.1


def test_delayed_popup_does_not_send_enter_to_main_window(monkeypatch):
    driver,clock,keys=setup(monkeypatch,appears=.11)
    driver.confirm_signature(20)
    assert keys==['{ENTER}'] and .11<=clock.now<.15


def test_missing_popup_sends_no_enter(monkeypatch):
    driver,clock,keys=setup(monkeypatch,appears=10)
    with pytest.raises(AutomationError):driver.confirm_signature(20)
    assert not keys


def test_foreign_window_sends_no_enter(monkeypatch):
    driver,clock,keys=setup(monkeypatch,foreground=lambda:40)
    with pytest.raises(AutomationError):driver.confirm_signature(20)
    assert not keys


@pytest.mark.parametrize('focus,controls',[
    (32,None),
    (31,[Control(31,'ОК')]),
    (31,[Control(31,'ОК'),Control(32,'Отмена'),Control(33,'','Edit')]),
])
def test_unexpected_popup_is_not_accepted(monkeypatch,focus,controls):
    driver,clock,keys=setup(monkeypatch,focus=focus,controls=controls)
    with pytest.raises(AutomationError):driver.confirm_signature(20)
    assert not keys


def test_stop_cancels_confirmation(monkeypatch):
    driver,clock,keys=setup(monkeypatch)
    driver.stop.event.is_set=lambda:True
    with pytest.raises(StopRequested):driver.confirm_signature(20)
    assert not keys


def test_confirmation_is_not_retried_if_window_does_not_close(monkeypatch):
    driver,clock,keys=setup(monkeypatch)
    monkeypatch.setattr(pywinauto.keyboard,'send_keys',lambda key,**kwargs:keys.append(key))
    with pytest.raises(AutomationError):driver.confirm_signature(20)
    assert keys==['{ENTER}']
