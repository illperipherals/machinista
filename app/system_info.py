"""Linux resource snapshots; slow filesystem probes run outside the UI thread."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import time
from app.ups import read_status

def core_page_count(stats, controller='mikro'):
    size=8 if controller=='mk2' else 4
    return (len(stats.get('cpu_cores',[]))+size-1)//size

def system_page_count(stats, controller='mikro'):
    # Summary/brand pages, per-core pages, then every storage page.
    return (1 if controller == 'mk2' else 2) + core_page_count(stats,controller) + max(1, (len(stats['storage']) + 1)//2) + int(stats.get('ups') is not None)

def read_resources(root, sources, previous=None, proc=Path('/proc')):
    cpu=None;cores=[];current={}
    old=previous if isinstance(previous,dict) else {'cpu':previous} if previous else {}
    def utilization(key,values):
        total,idle=sum(values),values[3]+values[4];current[key]=(total,idle)
        before=old.get(key)
        if before and total>before[0] and idle>=before[1]:
            return max(0,min(100,100*(1-(idle-before[1])/(total-before[0]))))
        return None
    try:
        for line in (proc/'stat').read_text().splitlines():
            key,*parts=line.split()
            if key!='cpu' and not (key.startswith('cpu') and key[3:].isdigit()):continue
            values=list(map(int,parts[:8]))
            if len(values)<5:continue
            percent=utilization(key,values)
            if key=='cpu':cpu=percent
            else:cores.append(dict(id=int(key[3:]),percent=percent))
        cores.sort(key=lambda core:core['id'])
    except (OSError,ValueError,IndexError):pass
    ram = None
    try:
        values = {k: int(v.split()[0])*1024 for k,v in (line.split(':',1) for line in (proc/'meminfo').read_text().splitlines())}
        total = values['MemTotal']; available = values['MemAvailable']
        if total > 0: ram = {'total': total, 'used': max(0, total-available), 'percent': max(0, min(100, 100*(total-available)/total))}
    except (OSError, ValueError, KeyError):
        pass
    disks = []
    root = Path(root)
    samples = root / 'samples'
    for name, path in [('SD CARD', samples if samples.is_mount() else root)] + [(s.name, s.path) for s in sources if s.name != 'SD CARD']:
        try:
            if not path.is_dir():continue
            usage = shutil.disk_usage(path)
            disks.append({'name': name, 'total': usage.total, 'used': usage.used, 'percent': 100*usage.used/usage.total if usage.total else 0})
        except OSError:
            continue
    return {'cpu': cpu, 'cpu_cores':cores, 'ram': ram, 'storage': disks, 'ups': read_status()}, current

class SystemMonitor:
    def __init__(self, root):
        self.root = root; self.previous = None; self.future = None; self.next_read = 0; self.active = False
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='system-info')
        self.last_ups = None; self.seen_ups = False; self.last_alert = None; self.notice_until = 0

    def _read(self, active, sources, previous):
        if active:
            stats, previous = read_resources(self.root, sources, previous)
            return stats, previous, stats.get('ups')
        return None, previous, read_status()

    def update(self, app, now=None):
        now = time.monotonic() if now is None else now
        if self.future is not None and self.future.done():
            try:
                stats, self.previous, ups = self.future.result()
                if stats is not None:
                    app.system_stats = stats
                if ups is not None:
                    self.seen_ups = True
                elif self.seen_ups:
                    ups = dict(ok=False, state='unavailable')
                self.last_ups = now
                if ups is not None:
                    ups = dict(ups)
                    alert = ups.get('battery_alert') if ups.get('ok') else 'unknown'
                    if alert == 'low' and self.last_alert != 'low':
                        self.notice_until = now + 5
                    self.last_alert = alert
                    notice = 'SHUTDOWN BLOCKED' if ups.get('shutdown_state') == 'blocked' else 'SHUTTING DOWN' if ups.get('shutdown_state') == 'requested' else 'CRITICAL BATTERY' if alert == 'critical' else 'LOW BATTERY' if alert == 'low' and now < self.notice_until else ''
                    ups['hud_notice'] = notice
                app.system_stats['ups'] = ups
            except Exception:
                if self.seen_ups:
                    app.system_stats['ups'] = dict(ok=False, state='unavailable')
            self.future = None
        if self.seen_ups and self.last_ups is not None and now - self.last_ups > 10:
            app.system_stats['ups'] = dict(ok=False, state='unavailable')
        active = app.page == 'SYSTEM'
        if active and not self.active:
            self.previous = None; self.next_read = 0
        self.active = active
        if self.future is None and now >= self.next_read:
            sources = tuple(app.browser.sources) if active else ()
            self.future = self.pool.submit(self._read, active, sources, self.previous)
            self.next_read = now + 1

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
