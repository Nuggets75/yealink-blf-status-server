#!/usr/bin/env python3
"""T7 BLF callback: schedule a phone-side 3CX call after account-2 INVITE ends.

Only callable from an authenticated Asterisk dialplan branch. An explicit
per-phone 3CX SIP identity is required; Asterisk does not call 3CX directly.
"""
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
LOG = logging.getLogger('blf-dial')
DB_PATH = Path(os.getenv('BLF_STATE_DIR', '/var/lib/asterisk/blf')) / 'state.sqlite3'
ASTERISK_CLI = '/usr/sbin/asterisk'


def authorized_option(phone_id, callflow, db_path=None):
    """Resolve only an active phone and unambiguous in-tenant callflow alias."""
    if not isinstance(phone_id, str) or not re.fullmatch(r'[1-9][0-9]{0,9}', phone_id):
        return None
    if not isinstance(callflow, str) or not re.fullmatch(r'[0-9]{1,20}', callflow):
        return None
    db_path = Path(db_path) if db_path else DB_PATH
    try:
        db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=4)
        db.row_factory = sqlite3.Row
        try:
            phone = db.execute('''SELECT p.id,p.tenant_id,p.sip_user,p.profile1_uri
                                  FROM phones p JOIN tenants t ON t.id=p.tenant_id
                                  WHERE p.id=? AND p.active=1 AND t.active=1''',
                               (int(phone_id),)).fetchone()
            if not phone or not phone['profile1_uri']:
                return None
            statuses = db.execute('''SELECT id,extension,callflow,blf_key FROM status_items
                                     WHERE tenant_id=?''',(phone['tenant_id'],)).fetchall()
        finally:
            db.close()
    except (OSError, sqlite3.Error) as ex:
        LOG.error('DB not ready for callback: %s',type(ex).__name__)
        return None
    hits = [st for st in statuses if st['callflow'] == callflow and st['blf_key'] is not None]
    if len(hits) != 1 or any(str(st['extension']) == callflow for st in statuses):
        return None
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,63}', phone['sip_user']):
        return None
    # Note: URI itself is NOT interpolated into a shell command. It is only
    # used in a config file after strict validation in app.py.
    return (f'blf_cf_t{phone["tenant_id"]}_{callflow}_p{phone["id"]}', phone['sip_user'])


def schedule(phone_id, callflow):
    if authorized_option(phone_id, callflow) is None:
        LOG.warning('Denied T7 callback (not configured for this phone/alias)')
        return False
    try:
        subprocess.Popen([sys.executable, os.path.realpath(__file__), 'deliver', phone_id, callflow],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
        return True
    except OSError:
        LOG.exception('Could not schedule T7 dial callback')
        return False


def deliver(phone_id, callflow):
    # The caller is hung up by the dialplan immediately after schedule(). The
    # delay is a best-effort settling interval; exact firmware timing is not
    # guaranteed and must be measured on a T73W.
    time.sleep(1.2)
    selected = authorized_option(phone_id, callflow)
    if selected is None:
        LOG.warning('Aborted T7 callback: configuration removed/inactive')
        return False
    option, endpoint = selected
    try:
        result = subprocess.run([ASTERISK_CLI, '-rx',
                                 f'pjsip send notify {option} endpoint {endpoint}'],
                                capture_output=True, timeout=6, text=True)
        if result.returncode or 'No such command' in result.stdout or 'Unable' in result.stderr:
            LOG.error('Asterisk NOTIFY failed: rc=%s %s',result.returncode,result.stderr[:300])
            return False
        return True
    except (subprocess.TimeoutExpired, OSError):
        LOG.exception('Asterisk CLI could not send T7 callback')
        return False


def main(argv):
    if len(argv) != 3 or argv[0] not in ('schedule','deliver'):
        LOG.error('Expected mode phone-id numeric-callflow')
        return 2
    mode, phone_id, callflow = argv
    return 0 if (schedule(phone_id,callflow) if mode=='schedule' else deliver(phone_id,callflow)) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
