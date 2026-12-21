"""Read Wi-Fi lab receiver status over interactive SSH without changing settings."""
from pathlib import Path
from datetime import datetime
import subprocess

probe = """
import ipaddress, json, pathlib, socket, subprocess, sys
if socket.gethostname().split('.')[0] != 'wifi24-rx':
    sys.exit('Unexpected host')
def run(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=10)
    return result.stdout.strip()
print('carrier',pathlib.Path('/sys/class/net/eth0/carrier').read_text().strip())
print(run('ip','-br','-4','addr','show','eth0'))
print(run('ip','-4','route','show','dev','eth0'))
print(run('ip','-4','route','show','default'))
print(run('ip','-4','route','get','192.168.8.16'))
for line in run('nmcli','-g','GENERAL.CONNECTION,IP4.GATEWAY,DHCP4.OPTION','device','show','eth0').splitlines():
    if ' = ' not in line or 'dhcp_server_identifier' in line:
        print(line)
for dev in json.loads(run('ip','-j','-4','addr','show','eth0')):
    for a in dev.get('addr_info',[]):
        addr = a['local']
        net = ipaddress.ip_interface(addr+'/'+str(a['prefixlen'])).network
        if ipaddress.ip_address('192.168.8.16') not in net or addr=='192.168.8.16':
            continue
        print('Aterm',run('ping','-4','-I','eth0','-c','3','-W','1','192.168.8.16'))
        for port in (8081,5202):
            with socket.socket() as s:
                try:
                    s.bind((addr,port))
                    print(addr,port,'available')
                except OSError as e:
                    print(addr,port,str(e))
"""
log = Path(__file__).parent/'results'/datetime.now().strftime('wifi24-check-%Y%m%d-%H%M%S.txt')
log.write_text('Connecting...\n')
result = subprocess.run(['ssh','-T','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8',
                         'slab@wifi24-rx.local','python3 -'],input=probe.encode(),stdout=subprocess.PIPE)
log.write_bytes(result.stdout + f'\nexit {result.returncode}\n'.encode())
print(log.read_text(encoding='utf-8'))
