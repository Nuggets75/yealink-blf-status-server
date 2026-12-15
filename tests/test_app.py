"""End-to-end HTTP/security smoke tests without a live Asterisk process."""
import http.client
import importlib.util
import os
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock
import xml.etree.ElementTree as ET

SRC = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('blf', SRC/'app'/'app.py')
blf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(blf)
NOTIFY_SPEC = importlib.util.spec_from_file_location('notify_dial', SRC/'app'/'notify_dial.py')
notify_dial = importlib.util.module_from_spec(NOTIFY_SPEC)
NOTIFY_SPEC.loader.exec_module(notify_dial)

class BLFTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        blf.STATE_DIR = Path(self.tmp.name)/'state'
        blf.DB_PATH = blf.STATE_DIR/'state.sqlite3'
        blf.PJSIP_PATH = blf.STATE_DIR/'pjsip.conf'
        blf.EXT_PATH = blf.STATE_DIR/'extensions.conf'
        blf.NOTIFY_PATH = blf.STATE_DIR/'pjsip_notify.conf'
        blf.SOURCE_TEMPLATE=SRC/'templates'/'source-yealinkT4x.ph.xml'
        blf.SOURCE_TEMPLATE_T7=SRC/'templates'/'source-yealinkT7X.ph.xml'
        os.environ['ADMIN_PASSWORD'] = 'UnitTestAdminPasswordIsVeryLong123'
        os.environ['SIP_PASSWORD'] = 'legacy_password_1234567890'
        os.environ['API_TOKEN'] = 'legacy_api_token_12345678901234567890123456789'
        blf.LOGIN_FAILURES.clear()
        blf.API_ATTEMPTS.clear()
        blf.db_init()
        with blf.conn() as db:
            db.execute("UPDATE phones SET profile1_uri='123@pbx.example.org' WHERE tenant_id=1")
        blf.generate_configs()
        self.commands=[]
        self.old_ast=blf.ast
        blf.ast=lambda cmd,timeout=7: self.commands.append(cmd) or True
        self.server=blf.Server(('127.0.0.1',0), blf.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.cookie=None
        self.csrf=None
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)
        blf.ast=self.old_ast
        self.tmp.cleanup()
    def call(self,method,path,body=None,headers=None):
        con=http.client.HTTPConnection('127.0.0.1',self.server.server_port, timeout=5)
        h=headers.copy() if headers else {}
        if self.cookie: h['Cookie']=self.cookie
        con.request(method,path,body,headers=h)
        res=con.getresponse();data=res.read().decode();hd=dict(res.getheaders());status=res.status;con.close()
        if 'Set-Cookie' in hd:self.cookie=hd['Set-Cookie'].split(';')[0]
        return status,data,hd
    def login(self):
        status,body,h=self.call('POST','/admin/login','password=UnitTestAdminPasswordIsVeryLong123',{'Content-Type':'application/x-www-form-urlencoded'})
        self.assertEqual(status,303)
        status,body,h=self.call('GET','/admin')
        self.assertEqual(status,200)
        self.csrf=re.search('name="csrf" value="([^"]+)"',body).group(1)
        return body
    def form(self,path,params):
        from urllib.parse import urlencode
        return self.call('POST',path,urlencode({'csrf':self.csrf,**params}),{'Content-Type':'application/x-www-form-urlencoded'})
    def api(self,key,val,path='/v1/status'):
        return self.call('POST',path,'{"value":'+str(val)+'}',{'Content-Type':'application/json','X-API-Key':key})
    def _create_exclusive_test_group(self, slugs=None):
        """Set up seven statuses, grouped as a mutually exclusive service."""
        self.login()
        slugs = slugs or ['spontanschaltung','anp','berta','carla','doris','emil','frank']
        for name in slugs:
            if name == 'spontanschaltung':
                continue
            code,_,_ = self.form('/admin/tenants/1/status', {
                'slug':name,'display_label':name.upper(),'blf_key':'','callflow':''})
            self.assertEqual(code,303)
        with blf.conn() as db:
            rows = db.execute('SELECT id,slug FROM status_items WHERE tenant_id=1 ORDER BY extension').fetchall()
        params = {'group_slug':'notdienst'}
        params.update({f'member_{r["id"]}':'1' for r in rows})
        code,_,_ = self.form('/admin/tenants/1/group',params)
        self.assertEqual(code,303)
        return slugs

    def test_exclusive_group_switches_seven_with_one_existing_status_post(self):
        names = self._create_exclusive_test_group()
        key = os.environ['API_TOKEN']
        html_code,html,_ = self.call('GET','/admin/tenants/1')
        self.assertEqual(html_code,200)
        self.assertIn('Exklusive Statusgruppen',html)
        self.assertIn('notdienst',html)
        self.commands.clear()
        code,body,_ = self.api(key,1,'/v1/status/anp')
        self.assertEqual(code,200)
        self.assertIn('"status":"anp"',body)
        self.assertEqual(len([s for s in self.commands if s.startswith('devstate change')]),7)
        with blf.conn() as db:
            rows = db.execute('SELECT slug,value FROM status_items WHERE tenant_id=1').fetchall()
            self.assertEqual({r['slug']:r['value'] for r in rows},
                             {name: 1 if name=='anp' else 0 for name in names})
        self.assertLess(self.commands.index('devstate change Custom:blf_t1_spontanschaltung NOT_INUSE'),
                        self.commands.index('devstate change Custom:blf_t1_anp BUSY'))
        self.commands.clear()
        self.assertEqual(self.api(key,1,'/v1/status/berta')[0],200)
        with blf.conn() as db:
            states = {r['slug']:r['value'] for r in db.execute('SELECT slug,value FROM status_items WHERE tenant_id=1')}
            self.assertEqual(states['anp'],0)
            self.assertEqual(states['berta'],1)
            self.assertEqual(sum(states.values()),1)
        self.assertEqual(self.api(key,0,'/v1/status/berta')[0],200)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT SUM(value) FROM status_items WHERE tenant_id=1').fetchone()[0],0)

    def test_exclusive_groups_isolated_from_other_tenants_and_ungrouped(self):
        self._create_exclusive_test_group()
        code,body,_ = self.form('/admin/tenants', {'name':'Kunde zwei','slug':'kunde-zwei'})
        self.assertEqual(code,200)
        other_key = re.search('class="secret">(blf_[^<]+)</div>',body).group(1)
        with blf.conn() as db:
            tid = db.execute("SELECT id FROM tenants WHERE slug='kunde-zwei'").fetchone()[0]
        code,_,_ = self.form(f'/admin/tenants/{tid}/status', {'slug':'anp','display_label':'ANP','blf_key':'2'})
        self.assertEqual(code,303)
        self.assertEqual(self.api(other_key,1,'/v1/status/anp')[0],200)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT value FROM status_items WHERE tenant_id=? AND slug=?',
                                        (tid,'anp')).fetchone()[0],1)
        self.assertEqual(self.api(os.environ['API_TOKEN'],1,'/v1/status/berta')[0],200)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT value FROM status_items WHERE tenant_id=? AND slug=?',
                                        (tid,'anp')).fetchone()[0],1)
        self.assertEqual(self.api(os.environ['API_TOKEN'],1,'/v1/status/ghost')[0],404)
        self.assertEqual(self.api(other_key,1,'/v1/status/berta')[0],404)

    def test_exclusive_group_requires_valid_members_and_can_be_removed(self):
        self.login()
        with blf.conn() as db:
            sid = db.execute("SELECT id FROM status_items WHERE tenant_id=1 AND slug='spontanschaltung'").fetchone()[0]
        path='/admin/tenants/1/group'
        self.assertEqual(self.form(path,{'group_slug':'notdienst',f'member_{sid}':'1'})[0],400)
        self.assertEqual(self.form(path,{'group_slug':'bad name',f'member_{sid}':'1'})[0],400)
        self.assertEqual(self.form(path,{'group_slug':'notdienst',f'member_{sid}':'1','member_999999':'1'})[0],400)
        self._create_exclusive_test_group()
        with blf.conn() as db:
            groups=db.execute('SELECT id FROM status_groups WHERE tenant_id=1').fetchall()
            self.assertEqual(len(groups),1)
        self.assertEqual(self.form('/admin/tenants/1/group-delete',{'group_slug':'notdienst'})[0],400)
        self.assertEqual(self.form('/admin/tenants/1/group-delete',{'group_slug':'notdienst','confirm':'1'})[0],303)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM status_groups WHERE tenant_id=1').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM status_items WHERE tenant_id=1 AND group_id IS NOT NULL').fetchone()[0],0)
        self.commands.clear()
        self.assertEqual(self.api(os.environ['API_TOKEN'],1,'/v1/status/berta')[0],200)
        self.assertEqual(len([s for s in self.commands if s.startswith('devstate change')]),1)

    def test_exclusive_group_cli_error_preserves_database_and_attempts_rollback(self):
        self._create_exclusive_test_group()
        self.assertEqual(self.api(os.environ['API_TOKEN'],1,'/v1/status/anp')[0],200)
        original_ast = blf.ast
        seen=[]
        def fail_third(cmd,timeout=7):
            seen.append(cmd)
            return len(seen)!=3
        blf.ast=fail_third
        try:
            status,_,_=self.api(os.environ['API_TOKEN'],1,'/v1/status/berta')
            self.assertEqual(status,503)
        finally:
            blf.ast=original_ast
        self.assertGreater(len(seen),3)  # includes attempt to restore already-sent states
        with blf.conn() as db:
            rows={r['slug']:r['value'] for r in db.execute('SELECT slug,value FROM status_items WHERE tenant_id=1')}
            self.assertEqual(rows['anp'],1)
            self.assertEqual(rows['berta'],0)
            self.assertEqual(sum(rows.values()),1)

    def test_exclusive_group_membership_conflict_and_tenant_deletion(self):
        self._create_exclusive_test_group()
        with blf.conn() as db:
            ids={r['slug']:r['id'] for r in db.execute('SELECT slug,id FROM status_items WHERE tenant_id=1')}
        self.assertEqual(self.form('/admin/tenants/1/group',{
            'group_slug':'anderer-notdienst',
            f'member_{ids["anp"]}':'1', f'member_{ids["berta"]}':'1'})[0],409)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM status_groups WHERE tenant_id=1').fetchone()[0],1)
        self.assertEqual(self.form('/admin/tenants/1/delete',{
            'confirm':'testanlage','password':'UnitTestAdminPasswordIsVeryLong123'})[0],303)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM status_groups').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM status_items').fetchone()[0],0)

    def test_exclusive_group_migration_keeps_legacy_statuses_and_api(self):
        with blf.conn() as db:
            old = db.execute('SELECT id,tenant_id,slug,extension,value,changed_at,display_label,blf_key,callflow,callflow_key FROM status_items').fetchall()
            db.execute('ALTER TABLE status_items RENAME TO old_status_items')
            db.execute('CREATE TABLE status_items (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL REFERENCES tenants(id), slug TEXT NOT NULL, extension INTEGER NOT NULL, value INTEGER NOT NULL DEFAULT 0, changed_at INTEGER NOT NULL, display_label TEXT NOT NULL DEFAULT "Status", blf_key INTEGER, callflow TEXT NOT NULL DEFAULT "", callflow_key INTEGER, UNIQUE(tenant_id,slug), UNIQUE(tenant_id,extension))')
            for row in old:
                db.execute('INSERT INTO status_items(id,tenant_id,slug,extension,value,changed_at,display_label,blf_key,callflow,callflow_key) VALUES(?,?,?,?,?,?,?,?,?,?)',tuple(row))
            db.execute('DROP TABLE old_status_items')
        blf.db_init()
        with blf.conn() as db:
            s=db.execute('SELECT slug,extension,group_id FROM status_items WHERE tenant_id=1').fetchone()
            self.assertEqual((s['slug'],s['extension'],s['group_id']),('spontanschaltung',9001,None))
        self.assertEqual(self.api(os.environ['API_TOKEN'],1)[0],200)

    def test_legacy_import(self):
        with blf.conn() as c:
            self.assertEqual(c.execute('SELECT sip_user FROM phones').fetchone()[0],'status01')
            self.assertIn('subscribe_context=blf_t1',blf.PJSIP_PATH.read_text())
            self.assertIn('9001,hint,Custom:blf_t1_spontanschaltung',blf.EXT_PATH.read_text())
    def test_admin_login_and_csrf(self):
        self.assertEqual(self.call('GET','/admin')[0],303)
        self.login()
        self.assertEqual(self.call('POST','/admin/tenants','name=Injected&slug=injected',{'Content-Type':'application/x-www-form-urlencoded'})[0],403)
    def test_multitenant_create_and_api_isolation(self):
        self.login()
        status,body,headers=self.form('/admin/tenants',{'name':'Kunde zwei','slug':'kunde-zwei'})
        self.assertEqual(status,200)
        key=re.search('class="secret">(blf_[^<]+)</div>',body).group(1)
        tid=re.search(r'Kennung: kunde-zwei · ID: (\d+)',body).group(1)
        self.assertEqual(self.api(key,1)[0],200)
        self.assertIn(f'devstate change Custom:blf_t{tid}_spontanschaltung BUSY',self.commands)
        self.assertEqual(self.api(key,1,'/v1/status/notbetrieb')[0],404)
        self.assertEqual(self.api('wrong'*20,1)[0],401)
        self.assertEqual(self.api(key,'true')[0],400)
        self.assertEqual(self.api(os.environ['API_TOKEN'],0)[0],200)
        self.assertIn('devstate change Custom:blf_t1_spontanschaltung NOT_INUSE',self.commands)
    def test_export_per_customer_template(self):
        self.login()
        status,body,headers=self.form('/admin/tenants/1/phone',{'label':'Telefon T54W'})
        self.assertEqual(status,303)
        pid=re.search(r'/admin/phones/(\d+)/settings',headers['Location']).group(1)
        status, xml, h=self.call('GET',f'/admin/phones/{pid}/template')
        self.assertEqual(status,200)
        ET.fromstring(xml)
        self.assertIn('linekey.1.line = 2',xml)
        self.assertIn('linekey.1.value = 9001',xml)
        self.assertIn('linekey.2.value = %%type%%',xml)
        self.assertIn('account.2.sip_server.1.address = blf.example.de',xml)
        self.assertIn('account.2.user_name = blf_t1_p',xml)
        self.assertIn('account.1.sip_server.1.address = %%pbx_ip%%',xml)
        self.assertNotIn('linekey.1.value = 951',xml)
        self.assertIn('y100000000066.cfg',xml)
        self.cookie=None
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/template')[0],303)
    def test_blf_label_default_customized_and_persisted(self):
        self.login()
        status,_,head=self.form('/admin/tenants/1/phone',{'label':'BLF Testtelefon'})
        self.assertEqual(status,303)
        pid=int(re.search(r'/admin/phones/(\d+)/settings',head['Location']).group(1))
        status,html,_=self.call('GET',f'/admin/phones/{pid}/settings')
        self.assertEqual(status,200)
        self.assertIn('name="blf_label" value="Status"',html)
        status,xml,_=self.call('GET',f'/admin/phones/{pid}/template')
        self.assertEqual(status,200)
        ET.fromstring(xml)
        self.assertEqual(xml.count('linekey.1.label = Status'),4)
        self.assertNotIn('linekey.1.label = Spontanschaltung',xml)
        custom='Bereitschaft & Alarm <Test>'
        status,xml,h=self.form(f'/admin/phones/{pid}/template',{'blf_label':custom})
        self.assertEqual(status,200)
        self.assertIn('attachment; filename=',h['Content-Disposition'])
        ET.fromstring(xml)
        self.assertEqual(xml.count('linekey.1.label = '+custom),4)
        self.assertIn('linekey.2.value = %%type%%',xml)
        with blf.conn() as db:
            row=db.execute('SELECT blf_label FROM phones WHERE id=?',(pid,)).fetchone()
            self.assertEqual(row['blf_label'],custom)
        status,html,_=self.call('GET',f'/admin/phones/{pid}/settings')
        self.assertEqual(status,200)
        self.assertIn('name="blf_label" value="Bereitschaft &amp; Alarm &lt;Test&gt;"',html)
        status,xml,_=self.call('GET',f'/admin/phones/{pid}/template')
        self.assertEqual(status,200)
        self.assertIn('linekey.1.label = '+custom,xml)
        self.assertEqual(self.api(os.environ['API_TOKEN'],1)[0],200)

    def test_blf_label_is_validated_and_protected_by_csrf(self):
        from urllib.parse import urlencode
        self.login()
        status,_,head=self.form('/admin/tenants/1/phone',{'label':'Security test'})
        pid=int(re.search(r'/admin/phones/(\d+)/settings',head['Location']).group(1))
        uri=f'/admin/phones/{pid}/template'
        for value in ('', 'X'*41, 'X\nlinekey.1.line = 1', 'ABC]]>XYZ', '\x00'):
            self.assertEqual(self.form(uri, {'blf_label':value})[0],400)
        payload=urlencode({'blf_label':'Changed'})
        self.assertEqual(self.call('POST',uri,payload,{'Content-Type':'application/x-www-form-urlencoded'})[0],403)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT blf_label FROM phones WHERE id=?',(pid,)).fetchone()[0],'Status')
        self.cookie=None
        self.assertEqual(self.call('POST',uri,payload,{'Content-Type':'application/x-www-form-urlencoded'})[0],303)

    def test_blf_label_independent_per_phone(self):
        self.login()
        ids=[]
        for name in ('Telefon A','Telefon B'):
            status,_,head=self.form('/admin/tenants/1/phone',{'label':name})
            self.assertEqual(status,303)
            ids.append(int(re.search(r'/admin/phones/(\d+)/settings',head['Location']).group(1)))
        status,xml,_=self.form(f'/admin/phones/{ids[0]}/template',{'blf_label':'Notbetrieb'})
        self.assertEqual(status,200)
        status,xml,_=self.call('GET',f'/admin/phones/{ids[1]}/template')
        self.assertEqual(status,200)
        self.assertEqual(xml.count('linekey.1.label = Status'),4)
        self.assertNotIn('linekey.1.label = Notbetrieb',xml)

    def test_blf_label_migration_of_legacy_phones(self):
        self.login()
        # Simulate the v1.3 phones table while preserving SIP logins.
        with blf.conn() as db:
            original=db.execute('SELECT id,sip_user,sip_password FROM phones ORDER BY id').fetchall()
            db.execute("CREATE TABLE old_phones (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL REFERENCES tenants(id), label TEXT NOT NULL, sip_user TEXT NOT NULL UNIQUE, sip_password TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL)")
            db.execute("INSERT INTO old_phones SELECT id,tenant_id,label,sip_user,sip_password,active,created_at FROM phones")
            db.execute('DROP TABLE phones')
            db.execute('ALTER TABLE old_phones RENAME TO phones')
        blf.db_init()
        with blf.conn() as db:
            after=db.execute('SELECT id,sip_user,sip_password,blf_label FROM phones ORDER BY id').fetchall()
        self.assertEqual([(x['id'],x['sip_user'],x['sip_password']) for x in original],
                         [(x['id'],x['sip_user'],x['sip_password']) for x in after])
        self.assertTrue(all(x['blf_label']=='Status' for x in after))

    def test_token_rotation_revokes_old(self):
        self.login()
        old=os.environ['API_TOKEN']
        status,body,_=self.form('/admin/tenants/1/rotate',{})
        self.assertEqual(status,200)
        new=re.search('class="secret">(blf_[^<]+)</div>',body).group(1)
        self.assertEqual(self.api(old,1)[0],401)
        self.assertEqual(self.api(new,1)[0],200)

    def test_api_key_reveal_requires_password_and_is_encrypted_at_rest(self):
        self.login()
        status,body,_=self.form('/admin/tenants',{'name':'Kunde mit key','slug':'kunde-key'})
        self.assertEqual(status,200)
        token=re.search('class="secret">(blf_[^<]+)</div>',body).group(1)
        tid=re.search(r'Kennung: kunde-key · ID: (\d+)',body).group(1)
        with blf.conn() as db:
            row=db.execute('SELECT token_hash,token_ciphertext FROM api_keys WHERE tenant_id=?',(tid,)).fetchone()
            self.assertNotIn(token,row['token_ciphertext'])
            self.assertEqual(row['token_hash'],blf.sha(token))
        status,ordinary,_=self.call('GET',f'/admin/tenants/{tid}')
        self.assertEqual(status,200)
        self.assertNotIn(token,ordinary)
        self.assertIn('API-Schlüssel anzeigen',ordinary)
        status,body,_=self.form(f'/admin/tenants/{tid}/reveal',{'password':'wrong-password'})
        self.assertEqual(status,403)
        self.assertNotIn(token,body)
        status,body,headers=self.form(f'/admin/tenants/{tid}/reveal',{'password':'UnitTestAdminPasswordIsVeryLong123'})
        self.assertEqual(status,200)
        self.assertIn(token,body)
        self.assertEqual(headers['Cache-Control'],'no-store')
        self.assertEqual(self.api(token,0)[0],200)

    def test_old_hash_only_key_needs_rotation(self):
        self.login()
        with blf.conn() as db:
            db.execute('UPDATE api_keys SET token_ciphertext=NULL WHERE tenant_id=1')
        status,body,_=self.call('GET','/admin/tenants/1')
        self.assertEqual(status,200)
        self.assertIn('nicht wiederherstellbar',body)
        status,body,_=self.form('/admin/tenants/1/reveal',{'password':'UnitTestAdminPasswordIsVeryLong123'})
        self.assertEqual(status,409)
        self.assertEqual(self.api(os.environ['API_TOKEN'],1)[0],200)
        status,body,_=self.form('/admin/tenants/1/rotate',{})
        self.assertEqual(status,200)
        new=re.search('class="secret">(blf_[^<]+)</div>',body).group(1)
        status,body,_=self.form('/admin/tenants/1/reveal',{'password':'UnitTestAdminPasswordIsVeryLong123'})
        self.assertEqual(status,200)
        self.assertIn(new,body)

    def test_phone_delete_confirmation_and_pjsip_revocation(self):
        self.login()
        status,body,headers=self.form('/admin/tenants/1/phone',{'label':'T46G test'})
        self.assertEqual(status,303)
        pid=int(re.search(r'/admin/phones/(\d+)/settings',headers['Location']).group(1))
        with blf.conn() as db:
            p=db.execute('SELECT sip_user FROM phones WHERE id=?',(pid,)).fetchone()
            user=p['sip_user']
        self.assertIn(f'[{user}]',blf.PJSIP_PATH.read_text())
        status,body,_=self.call('GET',f'/admin/phones/{pid}/settings')
        self.assertEqual(status,200)
        self.assertIn('Telefon dauerhaft löschen',body)
        self.assertEqual(self.form(f'/admin/phones/{pid}/delete',{'confirm':'wrong'})[0],400)
        with blf.conn() as db:
            self.assertIsNotNone(db.execute('SELECT id FROM phones WHERE id=?',(pid,)).fetchone())
        status,body,headers=self.form(f'/admin/phones/{pid}/delete',{'confirm':user})
        self.assertEqual(status,303)
        self.assertEqual(headers['Location'],'/admin/tenants/1')
        with blf.conn() as db:
            self.assertIsNone(db.execute('SELECT id FROM phones WHERE id=?',(pid,)).fetchone())
            self.assertIsNotNone(db.execute('SELECT id FROM audit WHERE action="phone_delete"').fetchone())
        self.assertNotIn(f'[{user}]',blf.PJSIP_PATH.read_text())
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/settings')[0],404)

    def test_legacy_g_model_export_and_first_key_mapping(self):
        self.login()
        status,body,headers=self.form('/admin/tenants/1/phone',{'label':'T46G'})
        self.assertEqual(status,303)
        pid=int(re.search(r'/admin/phones/(\d+)/settings',headers['Location']).group(1))
        status,xml,_=self.call('GET',f'/admin/phones/{pid}/template')
        self.assertEqual(status,200)
        root=ET.fromstring(xml)
        models={m.attrib['ua']:m.text for m in root.findall('.//models/model')}
        self.assertIn('SIP-T46G',models)
        self.assertIn('Yealink T46 [BLF testanlage]',models['SIP-T46G'])
        for model in ('SIP-T42G','SIP-T46G','SIP-T48G','SIP-T40G'):
            self.assertIn(model,models)
        for file in ('y100000000028.cfg','y100000000029.cfg','y100000000035.cfg','y100000000076.cfg'):
            self.assertIn(file,xml)
        self.assertIn('linekey.1.line = 2',xml)
        self.assertIn('linekey.2.value = %%type%%',xml)
        self.assertIn('account.2.sip_server.1.address = blf.example.de',xml)

    def test_existing_database_schema_migrates_without_losing_api_key(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            saved=(blf.STATE_DIR,blf.DB_PATH,blf.PJSIP_PATH,blf.EXT_PATH)
            try:
                blf.STATE_DIR=Path(tmp)/'state';blf.STATE_DIR.mkdir()
                blf.DB_PATH=blf.STATE_DIR/'state.sqlite3'
                blf.PJSIP_PATH=blf.STATE_DIR/'pjsip.conf'
                blf.EXT_PATH=blf.STATE_DIR/'extensions.conf'
                with sqlite3.connect(blf.DB_PATH) as old_db:
                    old_db.execute('CREATE TABLE api_keys (tenant_id INTEGER PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE)')
                    old_db.execute('INSERT INTO api_keys(tenant_id,token_hash) VALUES(1,?)',(blf.sha(os.environ['API_TOKEN']),))
                    old_db.execute('CREATE TABLE tenants (id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, name TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,created_at INTEGER NOT NULL)')
                    old_db.execute("INSERT INTO tenants VALUES(1,'testanlage','Testanlage',1,123)")
                blf.db_init()
                with blf.conn() as db:
                    row=db.execute('SELECT * FROM api_keys WHERE tenant_id=1').fetchone()
                    self.assertEqual(row['token_hash'],blf.sha(os.environ['API_TOKEN']))
                    self.assertEqual(blf.decrypt_api_key(row['token_ciphertext']),os.environ['API_TOKEN'])
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM tenants').fetchone()[0],1)
                self.assertTrue((blf.STATE_DIR/'.api-key-fernet.key').is_file())
                self.assertEqual((blf.STATE_DIR/'.api-key-fernet.key').stat().st_mode & 0o777,0o600)
            finally:
                blf.STATE_DIR,blf.DB_PATH,blf.PJSIP_PATH,blf.EXT_PATH=saved

    def test_encrypted_keys_require_original_key_file(self):
        self.login()
        with blf.conn() as db:
            self.assertTrue(db.execute('SELECT token_ciphertext FROM api_keys LIMIT 1').fetchone()[0])
        path=blf.STATE_DIR/'.api-key-fernet.key'
        path.unlink()
        with self.assertRaisesRegex(RuntimeError,'Backup'):
            blf.db_init()

    def test_tenant_delete_requires_confirmation_and_reauthentication(self):
        self.login()
        status, page, _ = self.call('GET','/admin/tenants/1')
        self.assertEqual(status,200)
        self.assertIn('Kunde dauerhaft löschen', page)
        url='/admin/tenants/1/delete'
        secret=os.environ['ADMIN_PASSWORD']
        self.assertEqual(self.form(url,{'confirm':'testanlage','password':'wrong'})[0],403)
        self.assertEqual(self.form(url,{'confirm':'wrong','password':secret})[0],400)
        from urllib.parse import urlencode
        self.assertEqual(self.call('POST',url,urlencode({'confirm':'testanlage','password':secret}),{'Content-Type':'application/x-www-form-urlencoded'})[0],403)
        with blf.conn() as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM tenants WHERE id=1').fetchone())
            self.assertIsNotNone(db.execute('SELECT 1 FROM api_keys WHERE tenant_id=1').fetchone())
        self.cookie=None
        self.assertEqual(self.call('POST',url,'csrf=dummy&confirm=testanlage&password=x',{'Content-Type':'application/x-www-form-urlencoded'})[0],303)

    def test_tenant_delete_removes_all_resources_and_retains_other_tenants(self):
        self.login()
        status,body,_=self.form('/admin/tenants',{'name':'Other customer','slug':'other-customer'})
        self.assertEqual(status,200)
        other_key=re.search('class="secret">(blf_[^<]+)</div>',body).group(1)
        other_tid=int(re.search(r'Kennung: other-customer · ID: (\d+)',body).group(1))
        status,_,headers=self.form('/admin/tenants/1/phone',{'label':'Delete me'})
        self.assertEqual(status,303)
        pid=int(re.search(r'/admin/phones/(\d+)/settings',headers['Location']).group(1))
        with blf.conn() as db:
            p=db.execute('SELECT sip_user FROM phones WHERE id=?',(pid,)).fetchone()
            user=p['sip_user']
        self.assertIn(user,blf.PJSIP_PATH.read_text())
        self.assertEqual(self.api(os.environ['API_TOKEN'],1)[0],200)
        status,body,headers=self.form('/admin/tenants/1/delete',{'confirm':'testanlage','password':os.environ['ADMIN_PASSWORD']})
        self.assertEqual(status,303)
        self.assertEqual(headers['Location'],'/admin')
        with blf.conn() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM tenants WHERE id=1').fetchone())
            for table in ('phones','status_items','api_keys','audit'):
                self.assertEqual(db.execute(f'SELECT count(*) FROM {table} WHERE tenant_id=1').fetchone()[0],0)
            self.assertIsNotNone(db.execute('SELECT 1 FROM tenants WHERE id=?',(other_tid,)).fetchone())
            event=db.execute("SELECT tenant_id,detail FROM audit WHERE action='tenant_delete'").fetchone()
            self.assertIsNone(event['tenant_id'])
            self.assertNotIn('testanlage',event['detail'])
        self.assertEqual(self.api(os.environ['API_TOKEN'],0)[0],401)
        self.assertEqual(self.api(other_key,1)[0],200)
        self.assertNotIn(user,blf.PJSIP_PATH.read_text())
        self.assertNotIn('[blf_t1]',blf.EXT_PATH.read_text())
        self.assertIn(f'[blf_t{other_tid}]',blf.EXT_PATH.read_text())
        self.assertEqual(self.call('GET','/admin/tenants/1')[0],404)
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/settings')[0],404)

    def test_last_tenant_delete_does_not_reimport_legacy_credentials_on_restart(self):
        self.login()
        url='/admin/tenants/1/delete'
        self.assertEqual(self.form(url,{'confirm':'testanlage','password':os.environ['ADMIN_PASSWORD']})[0],303)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM tenants').fetchone()[0],0)
            self.assertEqual(db.execute("SELECT value FROM settings WHERE key='legacy_import_processed'").fetchone()[0],'1')
        blf.db_init()
        blf.generate_configs()
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM tenants').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM phones').fetchone()[0],0)
        self.assertEqual(self.api(os.environ['API_TOKEN'],1)[0],401)

    def test_status_layout_multiple_keys_but_no_extra_dial_key(self):
        self.login()
        status,_,head=self.form('/admin/tenants/1/phone',{'label':'Reception T46S'})
        pid=int(re.search(r'/admin/phones/(\d+)/settings',head['Location']).group(1))
        with blf.conn() as db:
            sid=db.execute("SELECT id FROM status_items WHERE tenant_id=1 AND slug='spontanschaltung'").fetchone()[0]
        s,_,_=self.form('/admin/tenants/1/layout',{'status_id':str(sid),'display_label':'Notbetrieb',
                             'blf_key':'5','callflow':'951','callflow_key':'8'})
        self.assertEqual(s,303)
        s,_,_=self.form('/admin/tenants/1/status',{'slug':'feiertag','display_label':'Feiertag',
                             'blf_key':'2','callflow':'952','callflow_key':'4'})
        self.assertEqual(s,303)
        s,html,_=self.call('GET','/admin/tenants/1')
        self.assertEqual(s,200)
        self.assertNotIn('Separate 3CX-Anruftaste',html)
        self.assertNotIn('name="callflow_key"',html)
        s,xml,_=self.call('GET',f'/admin/phones/{pid}/template')
        self.assertEqual(s,200)
        ET.fromstring(xml)
        for line in ('linekey.5.line = 2','linekey.5.value = 9001','linekey.5.label = Notbetrieb',
                     'linekey.2.value = 9002','linekey.2.label = Feiertag',
                     'linekey.3.value = %%type%%','account.1.sip_server.1.address = %%pbx_ip%%'):
            self.assertIn(line,xml)
        self.assertNotIn('linekey.8.value = 951',xml)
        self.assertNotIn('linekey.4.value = 952',xml)
        with blf.conn() as db:
            values=db.execute('SELECT callflow,callflow_key FROM status_items WHERE tenant_id=1 ORDER BY extension').fetchall()
            self.assertEqual([r['callflow'] for r in values],['951','952'])
            self.assertTrue(all(r['callflow_key'] is None for r in values))
        self.assertIn('9002,hint,Custom:blf_t1_feiertag',blf.EXT_PATH.read_text())
        self.assertEqual(self.api(os.environ['API_TOKEN'],1,'/v1/status/feiertag')[0],200)

    def test_invalid_status_layout_collision_and_never_write_bad_xml(self):
        self.login()
        with blf.conn() as db:
            sid=db.execute("SELECT id FROM status_items WHERE tenant_id=1 AND slug='spontanschaltung'").fetchone()[0]
        url='/admin/tenants/1/layout'
        for changes in (
            {'blf_key':'0'}, {'blf_key':'28'},
            {'blf_key':'1','callflow':'9\nlinekey.2.line = 2'},
            {'blf_key':'1','display_label':'Bad]]>foo'},
        ):
            params={'status_id':str(sid),'display_label':'Status','blf_key':'1','callflow':''}
            params.update(changes)
            self.assertEqual(self.form(url,params)[0],400,params)
        self.assertEqual(self.form('/admin/tenants/1/status',
                          {'slug':'feiertag','display_label':'Feiertag','blf_key':'1'})[0],400)
        self.assertEqual(self.form('/admin/tenants/1/status',
                          {'slug':'feiertag','display_label':'Feiertag','blf_key':'2'})[0],303)
        self.assertEqual(self.form('/admin/tenants/1/layout',{'status_id':str(sid),
                          'display_label':'Status','blf_key':'2','callflow':''})[0],400)
        with blf.conn() as db:
            row=db.execute('SELECT blf_key,callflow,callflow_key FROM status_items WHERE id=?',(sid,)).fetchone()
            self.assertEqual(row['blf_key'],1)
            self.assertFalse(row['callflow'])
            self.assertIsNone(row['callflow_key'])

    def test_legacy_second_dial_key_dropped_after_restart(self):
        with blf.conn() as db:
            db.execute("UPDATE status_items SET callflow_key=8,callflow='951' WHERE tenant_id=1 AND extension=9001")
            db.commit()
        blf.db_init()
        with blf.conn() as db:
            row=db.execute('SELECT blf_key,callflow,callflow_key FROM status_items WHERE tenant_id=1 AND extension=9001').fetchone()
            self.assertEqual(row['blf_key'],1)
            self.assertEqual(row['callflow'],'951')
            self.assertIsNone(row['callflow_key'])

    def test_auto_blf_extension_per_tenant_and_no_global_collision(self):
        self.login()
        status,body,_=self.form('/admin/tenants',{'name':'Other','slug':'other'})
        self.assertEqual(status,200)
        t2=int(re.search(r'Kennung: other · ID: (\d+)',body).group(1))
        for tid in (1,t2):
            self.assertEqual(self.form(f'/admin/tenants/{tid}/status',
                            {'slug':'alarm','display_label':'Alarm','blf_key':'2'})[0],303)
        with blf.conn() as db:
            results=db.execute("SELECT tenant_id,extension FROM status_items WHERE slug='alarm' ORDER BY tenant_id").fetchall()
            self.assertEqual([r['extension'] for r in results],[9002,9002])
        self.assertIn('9002,hint,Custom:blf_t1_alarm',blf.EXT_PATH.read_text())
        self.assertIn(f'9002,hint,Custom:blf_t{t2}_alarm',blf.EXT_PATH.read_text())

    def test_template_ignores_unsupported_key_on_legacy_group(self):
        self.login()
        with blf.conn() as db:
            sid=db.execute("SELECT id FROM status_items WHERE tenant_id=1 AND slug='spontanschaltung'").fetchone()[0]
        self.assertEqual(self.form('/admin/tenants/1/layout',
                          {'status_id':str(sid),'display_label':'Status','blf_key':'26',
                           'callflow':'951'})[0],303)
        status,_,head=self.form('/admin/tenants/1/phone',{'label':'Model export'})
        pid=int(re.search(r'/admin/phones/(\d+)/settings',head['Location']).group(1))
        status,xml,_=self.call('GET',f'/admin/phones/{pid}/template')
        self.assertEqual(status,200)
        ET.fromstring(xml)
        self.assertIn('linekey.26.value = 9001',xml)
        self.assertNotIn('linekey.27.value = 951',xml)
        self.assertIn('{IF ua=SIP-T40G}',xml) if 'linekey.1.value = 9001' in xml else None


    def test_t7x_template_download_for_t73w_and_other_models(self):
        self.login()
        status, _, head = self.form('/admin/tenants/1/phone', {'label': 'T73W'} )
        self.assertEqual(status, 303)
        pid = int(re.search(r'/admin/phones/(\d+)/settings', head['Location']).group(1))
        status, page, _ = self.call('GET', f'/admin/phones/{pid}/settings')
        self.assertEqual(status, 200)
        self.assertIn('template?family=t7x', page)
        self.assertIn('template?family=t4x', page)
        status, xml, headers = self.call('GET', f'/admin/phones/{pid}/template?family=t7x')
        self.assertEqual(status, 200)
        self.assertIn('-t7x.xml', headers['Content-Disposition'])
        root = ET.fromstring(xml)
        names = {m.attrib['ua']: m.text for m in root.findall('.//models/model')}
        models = {'SIP-T73U', 'SIP-T73W', 'SIP-T74U', 'SIP-T74W', 'SIP-T77U', 'SIP-T85W', 'SIP-T87W'}
        self.assertEqual(set(names), models)
        cfg_names = {m.attrib['name'] for m in root.findall('.//filename/model')}
        self.assertEqual(set(names.values()), cfg_names)
        self.assertIn('y200000000183.cfg', xml)  # T73W
        self.assertIn('y200000000186.cfg', xml)  # T73U
        self.assertIn('y200000000184.cfg', xml)  # T74W
        self.assertNotIn('y000000000183.cfg', xml)
        self.assertEqual(xml.count('linekey.1.value = 9001'), 4)  # 4 model groups, 7 models
        self.assertEqual(xml.count('linekey.1.line = 2'), 4)
        self.assertEqual(xml.count('linekey.1.label = Status'), 4)
        self.assertEqual(xml.count('account.2.enable = 1'), 1)
        self.assertEqual(xml.count('account.2.password = '), 1)
        self.assertIn('account.2.sip_server.1.address = blf.example.de', xml)
        self.assertIn('account.1.sip_server.1.address = %%pbx_ip%%', xml)
        self.assertIn('linekey.2.value = %%type%%', xml)
        self.assertIn('{IF blf2}', xml)
        self.assertIn('expansion_module.1.key.1', xml)
        self.assertNotIn('linekey.1.value = 951', xml)

    def test_t7x_multiple_status_key_positions_and_3cx_keys_untouched(self):
        self.login()
        with blf.conn() as db:
            sid = db.execute('SELECT id FROM status_items WHERE tenant_id=1 AND extension=9001').fetchone()[0]
        self.assertEqual(self.form('/admin/tenants/1/layout', {
            'status_id': str(sid), 'display_label':'Spontan', 'blf_key':'5', 'callflow':'951'
        })[0], 303)
        self.assertEqual(self.form('/admin/tenants/1/status', {
            'slug':'notbetrieb', 'display_label':'Notbetrieb', 'blf_key':'27', 'callflow':'953'
        })[0], 303)
        with blf.conn() as db:
            p = dict(db.execute('SELECT * FROM phones WHERE tenant_id=1').fetchone())
            t = dict(db.execute('SELECT * FROM tenants WHERE id=1').fetchone())
        xml = blf.build_template(p, t, 'sip.example.org', 5062, family='t7x')
        root = ET.fromstring(xml)
        self.assertEqual(xml.count('linekey.5.value = 951'), 4)
        self.assertEqual(xml.count('linekey.27.value = 953'), 4)
        self.assertEqual(xml.count('linekey.5.label = Spontan'), 4)
        self.assertEqual(xml.count('linekey.27.label = Notbetrieb'), 4)
        self.assertEqual(xml.count('linekey.5.line = 2'), 4)
        self.assertIn('linekey.1.value = %%type%%', xml)
        self.assertIn('linekey.2.value = %%type%%', xml)
        self.assertIn('linekey.26.value = %%type%%', xml)
        self.assertNotIn('linekey.5.value = %%type%%', xml)
        self.assertNotIn('linekey.27.value = %%type%%', xml)
        # T4/T5 remains a distinct family, using its original models and y100 prefix.
        t4 = blf.build_template(p, t, 'sip.example.org', 5062, family='t4x')
        self.assertIn('y100000000066.cfg', t4)
        self.assertIn('SIP-T54W', t4)
        self.assertNotIn('SIP-T73W', t4)
        self.assertNotIn('y200000000183.cfg', t4)
        self.assertEqual(len(root.findall('.//models/model')), 7)

    def test_t7x_template_rejects_bad_family_and_requires_admin(self):
        self.login()
        status, _, head = self.form('/admin/tenants/1/phone', {'label':'T7 security'})
        pid = int(re.search(r'/admin/phones/(\d+)/settings', head['Location']).group(1))
        self.assertEqual(self.call('GET', f'/admin/phones/{pid}/template?family=unknown')[0], 400)
        with blf.conn() as db:
            p = db.execute('SELECT * FROM phones WHERE id=?', (pid,)).fetchone()
            t = db.execute('SELECT * FROM tenants WHERE id=1').fetchone()
        with self.assertRaises(ValueError):
            blf.build_template(p, t, 'sip.example.org', 5062, family='invalid')
        self.cookie = None
        self.assertEqual(self.call('GET', f'/admin/phones/{pid}/template?family=t7x')[0], 303)

    def test_t7x_original_model_keys_remain_if_no_status_assigned(self):
        self.login()
        with blf.conn() as db:
            p = dict(db.execute('SELECT * FROM phones WHERE tenant_id=1').fetchone())
            t = dict(db.execute('SELECT * FROM tenants WHERE id=1').fetchone())
        xml = blf.build_template(p,t,'sip.example.org',5062,statuses=[],family='t7x')
        ET.fromstring(xml)
        self.assertEqual(xml.count('linekey.1.value = %%type%%'), 4)
        self.assertNotIn('linekey.1.value = 9001',xml)
        self.assertIn('account.2.enable = 1',xml)


    def test_t7_profile1_field_requires_csrf_validates_and_persists(self):
        self.login()
        with blf.conn() as db:
            phone = db.execute('SELECT id FROM phones WHERE tenant_id=1').fetchone()['id']
        path = f'/admin/phones/{phone}/profile1'
        self.assertIn('3CX-SIP-Identitaet',self.call('GET',f'/admin/phones/{phone}/settings')[1])
        self.assertEqual(self.call('POST',path,'profile1_uri=abc%40pbx.example.com',
                         {'Content-Type':'application/x-www-form-urlencoded'})[0],403)
        for invalid in ['foo', '123@', '123@pbx.example.org\nContent=evil',
                        '123@pbx.example.org&outgoing_uri=bad', '123@pbx.example.org:99999']:
            self.assertEqual(self.form(path,{'profile1_uri':invalid})[0],400,invalid)
        self.assertEqual(self.form(path,{'profile1_uri':'432@pbx.example.org:5060'})[0],303)
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT profile1_uri FROM phones WHERE id=?',(phone,)).fetchone()[0],
                             '432@pbx.example.org:5060')
        blf.db_init()
        with blf.conn() as db:
            self.assertEqual(db.execute('SELECT profile1_uri FROM phones WHERE id=?',(phone,)).fetchone()[0],
                             '432@pbx.example.org:5060')

    def test_t7_without_account1_uri_refuses_callflow_export(self):
        self.login()
        with blf.conn() as db:
            pid=db.execute('SELECT id FROM phones WHERE tenant_id=1').fetchone()[0]
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()[0]
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Spontan','blf_key':'1','callflow':'951'})[0],303)
        self.assertEqual(self.form(f'/admin/phones/{pid}/profile1',{'profile1_uri':''})[0],303)
        code,msg,_=self.call('GET',f'/admin/phones/{pid}/template?family=t7x')
        self.assertEqual(code,400)
        self.assertIn('Profil 1',msg)
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/template?family=t4x')[0],200)
        notify=blf.NOTIFY_PATH.read_text()
        self.assertNotIn('Content=key=number=951',notify)

    def test_t7_notifies_are_per_phone_and_require_authenticated_endpoint(self):
        self.login()
        with blf.conn() as db:
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()[0]
            p1=db.execute('SELECT * FROM phones WHERE tenant_id=1').fetchone()
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Spontan','blf_key':'1','callflow':'951'})[0],303)
        code,_,head=self.form('/admin/tenants/1/phone',{'label':'T73W 2'})
        self.assertEqual(code,303)
        p2id=int(re.search(r'/admin/phones/(\d+)/settings',head['Location']).group(1))
        self.assertEqual(self.form(f'/admin/phones/{p2id}/profile1',{'profile1_uri':'555@other-pbx.example.org'})[0],303)
        with blf.conn() as db:
            p2=db.execute('SELECT * FROM phones WHERE id=?',(p2id,)).fetchone()
        cfg=blf.EXT_PATH.read_text()
        notify=blf.NOTIFY_PATH.read_text()
        self.assertIn(f'${{CHANNEL(endpoint)}}" = "{p1["sip_user"]}"',cfg)
        self.assertIn(f'${{CHANNEL(endpoint)}}" = "{p2["sip_user"]}"',cfg)
        self.assertIn(f'notify_dial.py schedule {p1["id"]} 951',cfg)
        self.assertIn(f'notify_dial.py schedule {p2id} 951',cfg)
        self.assertIn(f'[blf_cf_t1_951_p{p1["id"]}]',notify)
        self.assertIn(f'[blf_cf_t1_951_p{p2id}]',notify)
        self.assertIn('Content=key=number=951&outgoing_uri=123@pbx.example.org',notify)
        self.assertIn('Content=key=number=951&outgoing_uri=555@other-pbx.example.org',notify)
        self.assertNotIn('pjsip send notify',cfg)
        self.assertNotIn(p1['sip_password'],notify)
        self.assertNotIn(p2['sip_password'],notify)
        self.assertNotIn('Dial(PJSIP/',cfg)

    def test_t7_callback_rejects_unconfigured_disabled_and_cross_tenant(self):
        self.login()
        with blf.conn() as db:
            phone=db.execute('SELECT id FROM phones WHERE tenant_id=1').fetchone()[0]
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()[0]
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Spontan','blf_key':'1','callflow':'951'})[0],303)
        db_path=blf.DB_PATH
        self.assertEqual(notify_dial.authorized_option(str(phone),'951',db_path),
                         (f'blf_cf_t1_951_p{phone}',f'status01'))
        self.assertIsNone(notify_dial.authorized_option(str(phone),'952',db_path))
        self.assertIsNone(notify_dial.authorized_option(str(phone),';touch /tmp/bad',db_path))
        self.assertIsNone(notify_dial.authorized_option('1;rm','951',db_path))
        with blf.conn() as db:
            db.execute('UPDATE phones SET active=0 WHERE id=?',(phone,))
        self.assertIsNone(notify_dial.authorized_option(str(phone),'951',db_path))
        with blf.conn() as db:
            db.execute("UPDATE phones SET active=1,profile1_uri='' WHERE id=?",(phone,))
        self.assertIsNone(notify_dial.authorized_option(str(phone),'951',db_path))

    def test_t7_callback_uses_async_notify_and_no_direct_3cx_connection(self):
        self.login()
        with blf.conn() as db:
            phone=db.execute('SELECT id FROM phones WHERE tenant_id=1').fetchone()[0]
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()[0]
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Spontan','blf_key':'1','callflow':'951'})[0],303)
        old_db_path=notify_dial.DB_PATH
        notify_dial.DB_PATH=blf.DB_PATH
        try:
            with patch.object(notify_dial.subprocess,'Popen') as spawned:
                self.assertTrue(notify_dial.schedule(str(phone),'951'))
                args=spawned.call_args.args[0]
                self.assertEqual(args[-3:],['deliver',str(phone),'951'])
                self.assertNotIn('pbx.example.org',' '.join(args))
                self.assertTrue(spawned.call_args.kwargs['start_new_session'])
            with patch.object(notify_dial.time,'sleep') as sleep, patch.object(notify_dial.subprocess,'run') as command:
                command.return_value=MagicMock(returncode=0,stdout='Notify sent',stderr='')
                self.assertTrue(notify_dial.deliver(str(phone),'951'))
                sleep.assert_called_once()
                invoked=command.call_args.args[0]
                self.assertEqual(invoked,[notify_dial.ASTERISK_CLI,'-rx',
                                        f'pjsip send notify blf_cf_t1_951_p{phone} endpoint status01'])
        finally:
            notify_dial.DB_PATH=old_db_path

    def test_t7_per_key_seven_callflow_notify_actions(self):
        self.login()
        with blf.conn() as db:
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()[0]
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Person1','blf_key':'1','callflow':'951'})[0],303)
        for number in range(2,8):
            self.assertEqual(self.form('/admin/tenants/1/status',{
                'slug':f'person{number}','display_label':f'Person {number}',
                'blf_key':str(number),'callflow':str(950+number)})[0],303)
        notify=blf.NOTIFY_PATH.read_text()
        cfg=blf.EXT_PATH.read_text()
        for number in range(1,8):
            self.assertIn(f'Content=key=number={950+number}&outgoing_uri=123@pbx.example.org',notify)
            self.assertIn(f'notify_dial.py schedule 1 {950+number}',cfg)
        self.assertEqual(notify.count('Event=ACTION-URI'),7)
        self.assertEqual(cfg.count('notify_dial.py schedule 1 '),7)
        self.assertIn('exten => 9006,hint,Custom:blf_t1_person6',cfg)
        self.assertIn('exten => 956,hint,Custom:blf_t1_person6',cfg)

    def test_t7x_alias_single_key_956_preserves_internal_9006(self):
        self.login()
        for idx in range(2,7):
            code,_,_ = self.form('/admin/tenants/1/status', {
                'slug':f'person{idx}', 'display_label':f'Person {idx}',
                'blf_key':str(idx), 'callflow':str(950+idx)})
            self.assertEqual(code,303)
        with blf.conn() as db:
            items=db.execute('SELECT * FROM status_items WHERE tenant_id=1 ORDER BY extension').fetchall()
            self.assertEqual(items[5]['extension'],9006)
            p=db.execute('SELECT * FROM phones WHERE tenant_id=1').fetchone()
            tenant=db.execute('SELECT * FROM tenants WHERE id=1').fetchone()
        xml=blf.build_template(p,tenant,'sip.example.org',5062, family='t7x')
        ET.fromstring(xml)
        self.assertEqual(xml.count('linekey.6.value = 956'),4)
        self.assertEqual(xml.count('linekey.6.line = 2'),4)
        self.assertNotIn('linekey.6.value = 9006',xml)
        self.assertIn('features.default_account = 1',xml)
        self.assertIn('features.linekey_call_with_default_account = 0',xml)
        self.assertIn('blf.enhanced.idle.enable = 0',xml)
        self.assertIn('blf.enhanced.idle.idle.action =',xml)
        self.assertNotIn('blf.enhanced.idle.idle.action = newcall',xml)
        self.assertIn('blf.enhanced.talking.enable = 0',xml)
        self.assertNotIn('blf.enhanced.talking.idle.action = newcall',xml)
        self.assertIn('features.action_uri.enable = 1',xml)
        self.assertIn('features.action_uri_limit_ip = ',xml)
        self.assertNotIn('blf.enhanced.idle.idle.action = 951$Tinvite$',xml)
        self.assertIn('linekey.7.value = %%type%%',xml)
        self.assertIn('{IF blf7}',xml)
        generated=blf.EXT_PATH.read_text('utf-8')
        # Changes to status layout force regeneration of the per-tenant hints.
        self.assertIn('exten => 956,hint,Custom:blf_t1_person6',generated)
        self.assertIn('exten => 9006,hint,Custom:blf_t1_person6',generated)
        self.assertIn('exten => 956,1,NoOp(Yealink T7 callback via 3CX account 1)',generated)
        self.assertIn('notify_dial.py schedule',generated)
        self.assertIn('Content=key=number=956&outgoing_uri=123@pbx.example.org',blf.NOTIFY_PATH.read_text())
        self.assertNotIn('Dial(',generated)
        # T7 has one export; T4/T5 still uses its original BLF IDs.
        plain=blf.build_template(p,tenant,'sip.example.org',5062,family='t7x')
        t4=blf.build_template(p,tenant,'sip.example.org',5062,family='t4x')
        self.assertEqual(plain.count('linekey.6.value = 956'),4)
        self.assertNotIn('linekey.6.value = 956',t4)

    def test_t7x_alias_export_download_is_separate_and_requires_admin(self):
        self.login()
        code,_,h=self.form('/admin/tenants/1/phone',{'label':'Test T73W'})
        self.assertEqual(code,303)
        pid=int(re.search(r'/admin/phones/(\d+)/settings',h['Location']).group(1))
        with blf.conn() as db:
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()['id']
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Spontan', 'blf_key':'1','callflow':'951'})[0],303)
        self.assertEqual(self.form(f'/admin/phones/{pid}/profile1',{'profile1_uri':'103@pbx.example.org'})[0],303)
        code, page, _=self.call('GET',f'/admin/phones/{pid}/settings')
        self.assertEqual(code,200)
        self.assertIn('T7 XML herunterladen',page)
        self.assertNotIn('T7 bisherige 900x',page)
        self.assertEqual(page.count('href="/admin/phones/%s/template?family=t7x"' % pid), 1)
        self.assertNotIn('dial_mode=callflow_alias',page)
        code, xml, headers=self.call('GET',f'/admin/phones/{pid}/template?family=t7x')
        self.assertEqual(code,200)
        self.assertIn('-t7x.xml',headers['Content-Disposition'])
        self.assertEqual(xml.count('linekey.1.value = 951'),4)
        status, post_xml, post_headers = self.form(f'/admin/phones/{pid}/template',
                                                 {'blf_label':'Status','family':'t7x'})
        self.assertEqual(status,200)
        self.assertIn('-t7x.xml',post_headers['Content-Disposition'])
        self.assertEqual(post_xml.count('linekey.1.value = 951'),4)
        self.assertEqual(xml.count('linekey.1.line = 2'),4)
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/template?family=t4x&dial_mode=callflow_alias')[0],400)
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/template?family=t7x&dial_mode=bad')[0],400)
        self.cookie=None
        self.assertEqual(self.call('GET',f'/admin/phones/{pid}/template?family=t7x')[0],303)

    def test_t7x_alias_rejects_duplicate_and_reserved_callflows(self):
        self.login()
        with blf.conn() as db:
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()['id']
            p=db.execute('SELECT * FROM phones WHERE tenant_id=1').fetchone()
            tenant=db.execute('SELECT * FROM tenants WHERE id=1').fetchone()
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Spontan','blf_key':'1','callflow':'951'})[0],303)
        self.assertEqual(self.form('/admin/tenants/1/status', {
            'slug':'second','blf_key':'2','display_label':'Second','callflow':'951'})[0],303)
        with blf.conn() as db:
            items=db.execute('SELECT * FROM status_items WHERE tenant_id=1').fetchall()
        self.assertNotIn('exten => 951,hint',blf.EXT_PATH.read_text('utf-8'))
        with self.assertRaisesRegex(ValueError,'keine eindeutige'):
            blf.build_template(p,tenant,'sip.example.org',5062, statuses=items,
                               family='t7x')
        with blf.conn() as db:
            db.execute("UPDATE status_items SET callflow='9001' WHERE slug='second' AND tenant_id=1")
            db.commit()
            items=db.execute('SELECT * FROM status_items WHERE tenant_id=1').fetchall()
        with self.assertRaisesRegex(ValueError,'kollidiert'):
            blf.build_template(p,tenant,'sip.example.org',5062,statuses=items,
                               family='t7x')

    def test_t7x_alias_same_callflow_allowed_in_different_tenants(self):
        self.login()
        with blf.conn() as db:
            db.execute("UPDATE status_items SET callflow='956' WHERE tenant_id=1")
            db.execute("INSERT INTO tenants(slug,name,created_at) VALUES('zweiter','Zweiter',123)")
            tid=db.execute("SELECT id FROM tenants WHERE slug='zweiter'").fetchone()[0]
            db.execute('INSERT INTO status_items(tenant_id,slug,extension,value,changed_at,callflow) VALUES(?,?,?,?,?,?)',
                       (tid,'spontanschaltung',9001,0,123,'956'))
            db.commit()
        blf.generate_configs()
        txt=blf.EXT_PATH.read_text('utf-8')
        self.assertIn('exten => 956,hint,Custom:blf_t1_spontanschaltung',txt)
        self.assertIn(f'exten => 956,hint,Custom:blf_t{tid}_spontanschaltung',txt)

    def test_t7x_alias_seven_distinct_3cx_targets_and_group_status(self):
        """All seven physical keys use their own numbers and share group mechanics."""
        self.login()
        with blf.conn() as db:
            sid=db.execute('SELECT id FROM status_items WHERE tenant_id=1').fetchone()['id']
        self.assertEqual(self.form('/admin/tenants/1/layout',{
            'status_id':str(sid),'display_label':'Person 1',
            'blf_key':'1','callflow':'951'})[0],303)
        for number in range(2,8):
            self.assertEqual(self.form('/admin/tenants/1/status',{
                'slug':f'person{number}', 'display_label':f'Person {number}',
                'blf_key':str(number),'callflow':str(950+number)})[0],303)
        with blf.conn() as db:
            statuses=db.execute('SELECT * FROM status_items WHERE tenant_id=1 ORDER BY extension').fetchall()
            p=db.execute('SELECT * FROM phones WHERE tenant_id=1').fetchone()
            t=db.execute('SELECT * FROM tenants WHERE id=1').fetchone()
            self.assertEqual(len(statuses),7)
        xml=blf.build_template(p,t,'sip.example.org',5062, family='t7x')
        ET.fromstring(xml)
        hints=blf.EXT_PATH.read_text('utf-8')
        for number in range(1,8):
            self.assertEqual(xml.count(f'linekey.{number}.value = {950+number}'),4)
            self.assertEqual(xml.count(f'linekey.{number}.line = 2'),4)
            name='spontanschaltung' if number==1 else f'person{number}'
            self.assertIn(f'exten => {950+number},hint,Custom:blf_t1_{name}',hints)
            self.assertIn(f'exten => {9000+number},hint,Custom:blf_t1_{name}',hints)
        self.assertIn('linekey.8.value = %%type%%',xml)
        self.assertEqual(self.api(os.environ['API_TOKEN'],1,'/v1/status/person6')[0],200)
        with blf.conn() as db:
            row=db.execute('SELECT value FROM status_items WHERE tenant_id=1 AND extension=9006').fetchone()
            self.assertEqual(row['value'],1)


if __name__=='__main__': unittest.main()
