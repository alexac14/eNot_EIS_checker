"""Размещение окон в физических координатах, включая второй монитор."""
def native_handle(window):
    import win32gui
    return win32gui.GetAncestor(window.winfo_id(),2)

def center_child(window,parent,modal=False):
    import win32api,win32gui
    window.withdraw()
    window.transient(parent)
    jobs=[]
    def cancel(event):
        if event.widget is window:
            for job in jobs:
                try:window.after_cancel(job)
                except Exception:pass
    window.bind('<Destroy>',cancel,add='+')
    def position():
        if not window.winfo_exists() or not parent.winfo_exists():return
        window.update_idletasks()
        owner=native_handle(parent)
        handle=native_handle(window)
        left,top,right,bottom=win32gui.GetWindowRect(owner)
        a,b,c,d=win32gui.GetWindowRect(handle)
        width,height=c-a,d-b
        work=win32api.GetMonitorInfo(win32api.MonitorFromWindow(owner,2))['Work']
        x=max(work[0],min((left+right-width)//2,work[2]-width))
        y=max(work[1],min((top+bottom-height)//2,work[3]-height))
        win32gui.SetWindowPos(handle,0,x,y,0,0,0x1|0x4|0x10)
    def show():
        if not window.winfo_exists():return
        position()
        window.deiconify()
        window.lift()
        if modal:window.grab_set()
        jobs.append(window.after(220,position))
    jobs.append(window.after_idle(show))

def place_progress(window,rect,visible=True):
    import win32gui
    handle=native_handle(window)
    if not visible:
        win32gui.ShowWindow(handle,0)
        return
    left,top,right,bottom=rect
    a,b,c,d=win32gui.GetWindowRect(handle)
    width,height=c-a,d-b
    x=max(left,min(round(left+(right-left)*.53-width/2),right-width))
    y=max(top,min(round(top+(bottom-top)*.63),bottom-height-30))
    win32gui.SetWindowPos(handle,-1,x,y,0,0,0x1|0x10|0x40)
