"""记录当前采集进程的最后一次资源采样，不按交易对分摊。"""
import logging
import os
import sqlite3
import time

def process_memory():
    if os.name=="nt":
        import ctypes
        counters = (ctypes.c_ulonglong*12)()
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(counters),ctypes.sizeof(counters)):
            return counters[2]
    elif os.path.exists("/proc/self/statm"):
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1])*os.sysconf("SC_PAGE_SIZE")
    return None



class Runtime:
    def __init__(self):
        self.start = self.clock = time.monotonic()
        self.cpu = time.process_time()
        self.started = False

    def report(self,store,running):
        clock,cpu = time.monotonic(),time.process_time()
        elapsed = clock-self.clock
        load = (cpu-self.cpu)*100/elapsed if elapsed>=1 else None
        try:
            with store.db() as c:
                c.execute("""CREATE TABLE IF NOT EXISTS collector_runtime(
                    id INTEGER PRIMARY KEY,ts REAL,uptime REAL,cpu REAL,memory INTEGER,running INTEGER)""")
                c.execute("INSERT OR REPLACE INTO collector_runtime VALUES(1,?,?,?,?,?)",
                          (time.time(),clock-self.start,load,process_memory(),int(running)))
        except (sqlite3.Error,OSError) as exc:
            logging.warning("采集资源采样失败 %r",exc)
        self.clock,self.cpu,self.started = clock,cpu,True
